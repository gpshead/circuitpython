#!/usr/bin/env python3
"""Measure CircuitPython on small boards without the boards.

Builds the real firmware of each board, runs that exact image in the Renode emulator, and
reports firmware size, free heap, and the instructions and C stack that each benchmark takes.

    ./setup.sh                                 # once: compiler and emulator
    ./bench.py --out base                      # everything, for the tree this file is in
    ./bench.py --out new --tree ../../mybranch # the same for another checkout
    ./bench.py --compare base new              # before and after

See README.md for what the numbers can and can't show.
"""

import argparse
import bisect
import collections
import concurrent.futures
import gzip
import hashlib
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
CACHE = pathlib.Path(os.environ.get("SMALLBENCH_CACHE", "~/.cache/smallbench")).expanduser()
TOOLCHAIN = os.environ.get("SMALLBENCH_TOOLCHAIN", CACHE / "gcc15.3/bin")
RENODE = os.environ.get("SMALLBENCH_RENODE", CACHE / "renode/renode")

# soc: the platform in renode/. load: where firmware.bin goes. fs: where the CIRCUITPY drive is,
# in the chip's flash, or in a separate flash chip ("spi").
BOARDS = {
    "trinket_m0": dict(port="atmel-samd", soc="samd21", load=0x2000, fs=("flash", 0x2FF00)),
    "feather_m0_express": dict(port="atmel-samd", soc="samd21", load=0x2000, fs=("spi", 0)),
    "blues_cygnet": dict(port="stm", soc="stm32l433", load=0, fs=("flash", 0x4000)),
}
SOCS = {
    "samd21": dict(cs="Samd21Soc.cs", flash=0, flash_size=0x40000, ram=0x8000),
    "stm32l433": dict(cs="Stm32l433Soc.cs", flash=0x08000000, flash_size=0x40000, ram=0x10000),
}

BENCHMARKS = [p.stem for p in sorted((HERE / "benchmarks").glob("*.py")) if p.stem != "heap"]
# From tests/perf_bench, with the parameters it has for small targets. They are precompiled,
# since the biggest can't be compiled within a SAMD21's heap.
PERF_BENCH = {"bm_fannkuch": (50, 10), "bm_nqueens": (32, 10), "bm_wordcount": (50, 10)}

# Bytes that --noise puts in the heap before a benchmark, which moves everything after them.
SHIFTS = (16, 40, 100, 200, 300, 500, 900)

FOOTER = """
import gc
gc.collect()
print("@V used_before", gc.mem_alloc())
print("@B {name}")
_r = bench()
print("@E {name}")
print("@V result", _r)
_r = None
gc.collect()
print("@V used_after", gc.mem_alloc())
print("@Q")
"""
PERF_ADAPTER = """
import {name}
_run, _result = {name}.bm_setup({name}.bm_params[{params}])
def bench():
    _run()
    return _result()
"""


def die(message):
    sys.exit("bench.py: " + message)


def run(args, **kwargs):
    result = subprocess.run([str(a) for a in args], capture_output=True, text=True, **kwargs)
    if result.returncode:
        die(f"{' '.join(map(str, args))[:300]} failed:\n{(result.stdout + result.stderr)[-4000:]}")
    return result.stdout


class Tree:
    """A CircuitPython checkout and the toolchain that builds it."""

    def __init__(self, path, toolchain, builds):
        self.path = pathlib.Path(path).resolve()
        self.toolchain = pathlib.Path(toolchain).resolve()
        self.gcc = self.toolchain / "arm-none-eabi-gcc"
        if not self.gcc.exists():
            die(f"no compiler at {self.gcc}: run setup.sh, or give --toolchain")
        tag = hashlib.sha256(f"{self.path} {self.toolchain}".encode()).hexdigest()[:10]
        self.builds = pathlib.Path(builds).resolve() if builds else CACHE / "build" / tag
        self.env = dict(os.environ, PATH=f"{self.toolchain}:{os.environ['PATH']}")
        # The version string is part of the image, so hold it still: a tree with one more commit
        # must not differ in size because of it.
        self.env.setdefault("CP_VERSION", "11.0.1-24-gd80747f2")
        self.mpy_cross = self.path / "mpy-cross/build/mpy-cross"

    def make(self, port, board, *args, jobs=1):
        return run(
            [
                "make",
                "-s",
                f"-j{jobs}",
                "-C",
                self.path / "ports" / port,
                f"BOARD={board}",
                f"BUILD={self.builds / board}",
                *args,
            ],
            env=self.env,
        )

    def commit(self):
        git = ["git", "-C", self.path]
        dirty = run([*git, "status", "--porcelain", "-uno", "--ignore-submodules=all"]).strip()
        return run([*git, "rev-parse", "HEAD"]).strip() + (
            " with uncommitted changes" if dirty else ""
        )

    def tool(self, name, *args):
        return run([self.toolchain / f"arm-none-eabi-{name}", *args])


class Firmware:
    """One board's build: what is in the image, and what the emulator needs to know."""

    def __init__(self, tree, board):
        self.tree = tree
        self.board = board
        self.info = BOARDS[board]
        self.soc = SOCS[self.info["soc"]]
        self.dir = tree.builds / board
        self.elf = self.dir / "firmware.elf"
        self.bin = (self.dir / "firmware.bin").read_bytes()
        self.symbols = []
        for line in tree.tool("nm", "-S", "-n", self.elf).splitlines():
            m = re.match(r"([0-9a-f]+) (?:([0-9a-f]+) )?(\w) (\S+)", line)
            if m:
                self.symbols.append((int(m[1], 16), int(m[2] or "0", 16), m[3], m[4]))
        self.address = {name: address for address, _, _, name in self.symbols}
        self.config = self.read_config()
        self.sizes = self.read_sizes()

    def read_config(self):
        """Every macro as this board's build sees it."""
        flags = (
            self.tree.make(self.info["port"], self.board, "print-CFLAGS")
            .strip()
            .split("CFLAGS = ", 1)[1]
        )
        # What selects code. Flags holding spaces, such as USB names, break up here, harmlessly.
        flags = [f for f in flags.split() if re.match(r"-[DIUmf]|-std", f)]
        probe = '#include "py/mpconfig.h"\n#include "supervisor/shared/stack.h"\nSTACK (CIRCUITPY_DEFAULT_STACK_SIZE + CIRCUITPY_EXCEPTION_STACK_SIZE) PYSTACK (CIRCUITPY_PYSTACK_SIZE)\n'

        def cpp(*extra):
            return run(
                [self.tree.gcc, *flags, "-E", *extra, "-x", "c", "-"],
                input=probe,
                cwd=self.tree.path / "ports" / self.info["port"],
            )

        m = re.search(r"^STACK (.*) PYSTACK (.*)$", cpp("-P"), re.M)

        def number(expression):
            # Some ports take a size from the linker script, as the address of a symbol.
            expression = re.sub(
                r"\(uint32_t\)\s*&(\w+)", lambda s: str(self.address[s[1]]), expression
            )
            if not re.fullmatch(r"[\d\s()+*/xA-Fa-f-]+", expression):
                die(f"{self.board}: can't work out {expression}")
            return eval(expression)

        self.stack_size = number(m[1])
        self.pystack_size = number(m[2])
        macros = {}
        for line in cpp("-dM").splitlines():
            parts = line.split(None, 2)
            if re.match(r"(MICROPY|CIRCUITPY|MP|INTERNAL_FLASH)_", parts[1]):
                macros[parts[1]] = parts[2] if len(parts) > 2 else ""
        return macros

    def read_sizes(self):
        """Flash and RAM by section, from the linked file."""
        sections = {}
        for line in self.tree.tool("size", "-A", "-d", self.elf).splitlines():
            m = re.match(r"(\.\S+)\s+(\d+)\s+(\d+)", line)
            if m and int(m[2]):
                sections[m[1]] = (int(m[2]), int(m[3]))
        report = json.loads((self.dir / "firmware.size.json").read_text())
        top = (
            self.address["_ld_stack_top"]
            if "_ld_stack_top" in self.address
            else self.address["_estack"]
        )
        self.stack_top = top
        self.stack_low = top - self.stack_size
        ram_end = 0x20000000 + self.soc["ram"]
        data = sections.get(".data", (0, 0))[0]
        # .bss, and anything else that the linker script places before the heap
        heap_start = (
            self.address["_ld_heap_start"]
            if "_ld_heap_start" in self.address
            else self.address["_ebss"]
        )
        return {
            "flash_used": report["used_flash"],
            "flash_free": report["firmware_region"] - report["used_flash"],
            "ram_total": self.soc["ram"],
            "ram_static": heap_start - 0x20000000,
            "ram_static_data": data,
            "ram_static_bss": heap_start - 0x20000000 - data,
            "ram_stack": self.stack_size + (ram_end - top),
            "ram_heaps": self.stack_low - heap_start,
            "pystack": self.pystack_size,
            "sections": {k: v[0] for k, v in sections.items() if v[1] or k == ".text"},
        }

    def free_to_the_byte(self, ram, used):
        """Free heap when code.py starts, given a copy of the RAM and gc.mem_alloc().

        gc.mem_free() counts the RAM that the heap hasn't claimed yet, but rounded down to 1/16 of
        a power of two (tlsf_fit_size), so a small saving can show up as nothing or as 512 bytes.
        This adds up the same memory without asking the firmware.
        """
        word = lambda a: int.from_bytes(ram[a - 0x20000000 :][:4], "little")
        # The free blocks outside. The first one's size follows the allocator's control block.
        control = word(self.address["heap"])
        block = control + word(control + 20)
        unclaimed = 0
        while word(block) & ~3:
            size = word(block) & ~3
            if word(block) & 1:
                unclaimed = max(unclaimed, size)
            block += 4 + size
        # The heap itself: a mp_state_mem_area_t starts with its table's address and length, and a
        # few words later holds the ends of a pool with 64 bytes for each byte of that table.
        words = [w for (w,) in struct.iter_unpack("<I", ram)]
        pools = {
            words[k]: words[k + 1] - words[k]
            for i, (table, length) in enumerate(zip(words, words[1:-6]))
            if 0x20000000 < table < 0x20000000 + len(ram) and 0 < length < len(ram) // 64
            for k in range(i + 2, i + 6)
            if table < words[k] < words[k + 1] == words[k] + 64 * length <= 0x20000000 + len(ram)
        }
        return sum(pools.values()) - used + unclaimed


class Emulator:
    def __init__(self, renode, work):
        self.renode = renode
        self.work = work

    def run(self, jobs, name):
        """Run (firmware, image, spi image, profile, seconds) jobs one after another in one process."""
        script = [
            f"include @{HERE}/renode/{f}"
            for f in ("RegisterFile.cs", "Samd21Soc.cs", "Stm32l433Soc.cs", "Probe.cs")
        ]
        outputs = []
        for i, job in enumerate(jobs):
            fw = job["fw"]
            out = self.work / f"{name}-{i}.jsonl"
            outputs.append(out)
            script += [
                "emulation SetGlobalAdvanceImmediately true",
                f'mach create "{fw.info["soc"]}"',
                f"machine LoadPlatformDescription @{HERE}/renode/{fw.info['soc']}.repl",
                "logLevel 3",
                f"sysbus LoadBinary @{job['flash']} {fw.soc['flash']:#x}",
                f"cpu VectorTableOffset {fw.soc['flash'] + fw.info['load']:#x}",
            ]
            if job.get("spi"):
                script.append(f'sysbus.soc LoadSpiFlash "{job["spi"]}"')
            script += [
                f'sysbus.probe Watch "{out}" {fw.address["mp_hal_stdout_tx_strn_cooked"]:#x} {fw.stack_low:#x} {fw.stack_top:#x} {str(bool(job.get("profile"))).lower()}',
                f"sysbus.probe RunUntilDone {job.get('seconds', 60)}",
            ]
            if job.get("snapshot"):
                script.insert(
                    -1,
                    f'sysbus.probe SnapshotAt "{job.get("snapshot_at", "@B ")}" "{job["snapshot"]}" 0x20000000 {fw.soc["ram"]:#x}',
                )
            if job.get("save"):
                script.append(
                    f'sysbus.soc SaveSpiFlash "{job["save"]}"'
                    if fw.info["fs"][0] == "spi"
                    else f'sysbus.probe SaveMemory "{job["save"]}" {fw.soc["flash"]:#x} {fw.soc["flash_size"]:#x}'
                )
            script.append("Clear")
        path = self.work / f"{name}.resc"
        path.write_text("\n".join(script + ["quit"]) + "\n")
        # Its console needs an input that stays open: at end of file it spins, and leaks memory.
        with open(self.work / f"{name}.log", "w") as log:
            process = subprocess.Popen(
                [str(self.renode), "--disable-xwt", "--console", "--plain", str(path)],
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=log,
            )
            try:
                process.wait(timeout=1800)
            finally:
                process.kill()
        results = []
        for out in outputs:
            events = []
            if out.exists():
                for line in out.read_text().splitlines():
                    try:
                        events.append(json.loads(line))
                    except ValueError:
                        break
            if not events or not events[-1].get("finished"):
                tail = "\n".join(e["line"] for e in events if "line" in e)
                die(f"{out.stem} did not finish; see {path.with_suffix('.log')}\n{tail[-1500:]}")
            results.append(events)
        return results


def flash_image(fw):
    # Erased flash, except that the bootloader's area reads as zeros. The firmware reads a few
    # bytes there through a null pointer, and a real bootloader's vector table has zeros in them.
    image = bytearray(b"\xff" * fw.soc["flash_size"])
    image[: fw.info["load"]] = bytes(fw.info["load"])
    image[fw.info["load"] : fw.info["load"] + len(fw.bin)] = fw.bin
    return image


def formatted_drive(emulator, fw):
    """Let the firmware format its own drive on a first boot, then settle on a second.

    At each boot the firmware rewrites boot_out.txt if the text has changed, and a write leaves
    the drive's cache in another state. The Cygnet prints an uninitialized chip ID there, which
    differs between the first boot and the others.
    """
    models = b"".join(p.read_bytes() for p in sorted((HERE / "renode").iterdir()))
    key = hashlib.sha256(fw.bin + models + fw.board.encode() + b"settled").hexdigest()[:16]
    saved = CACHE / "drives" / f"{fw.board}-{key}.img"
    if not saved.exists():
        saved.parent.mkdir(parents=True, exist_ok=True)
        blank = emulator.work / f"{fw.board}-blank.img"
        blank.write_bytes(flash_image(fw))
        first = emulator.work / f"{fw.board}-first.img"
        second = emulator.work / f"{fw.board}-second.img"
        on_chip = fw.info["fs"][0] == "flash"
        emulator.run(
            [
                dict(
                    fw=fw,
                    flash=blank,
                    spi=None if on_chip else emulator.work / "absent.img",
                    save=first,
                ),
                dict(
                    fw=fw,
                    flash=first if on_chip else blank,
                    spi=None if on_chip else first,
                    save=second,
                ),
            ],
            f"{fw.board}-format",
        )
        shutil.move(second, saved)
    return saved


def with_files(fw, drive, files, stem):
    """Copy files onto a formatted drive; returns the flash image and the flash chip's image."""
    where, offset = fw.info["fs"]
    image = stem.with_suffix(".img")
    shutil.copyfile(drive, image)
    target = f"{image}@@{offset}"
    folders = sorted(
        {str(p) for name in files for p in pathlib.PurePosixPath(name).parents if str(p) != "."}
    )
    for folder in folders:
        if folder != "lib":  # the firmware made that one
            run(["mmd", "-i", target, f"::{folder}"])
    for name, data in files.items():
        source = stem.with_suffix(".tmp")
        source.write_bytes(data)
        run(["mcopy", "-o", "-i", target, source, f"::{name}"])
    if where == "flash":
        return image, None
    flash = stem.with_suffix(".flash")
    flash.write_bytes(flash_image(fw))
    return flash, image


def compiled(tree, source, name):
    """A .mpy file, made by the mpy-cross of the tree being measured."""
    with tempfile.TemporaryDirectory() as folder:
        out = pathlib.Path(folder) / "x.mpy"
        run([tree.mpy_cross, "-o", out, "-s", name, source])
        return out.read_bytes()


def program(tree, name):
    """The files a benchmark needs on the drive."""
    files = {}
    if name in PERF_BENCH:
        files[f"lib/{name}.mpy"] = compiled(
            tree, HERE.parent / "tests/perf_bench" / f"{name}.py", f"{name}.py"
        )
        code = PERF_ADAPTER.format(name=name, params=PERF_BENCH[name])
    else:
        code = (HERE / "benchmarks" / f"{name}.py").read_text()
    for wanted in " ".join(re.findall(r"^# files: (.*)$", code, re.M)).split():
        source = HERE / "lib" / wanted.replace(".mpy", ".py")
        files[f"lib/{wanted}"] = (
            compiled(tree, source, str(source.relative_to(HERE / "lib")))
            if wanted.endswith(".mpy")
            else source.read_bytes()
        )
    files["code.py"] = (
        code + (FOOTER.format(name=name) if name != "heap" else '\nprint("@Q")\n')
    ).encode()
    return files


def digest(events, name):
    """Turn a run's events into its figures."""
    figures = {}
    lines = [e["line"] for e in events if "line" in e]
    for line in lines:
        if line.startswith("@V "):
            _, key, value = line.split(" ", 2)
            figures[key] = int(value) if value.lstrip("-").isdigit() else value
    for e in events:
        if "begin" in e:
            figures["stack_from_reset"] = e["stack_before"]  # booting, compiling code.py, printing
        if "end" in e:
            figures.update(instructions=e["insns"], stack=e["stack"], ms=round(e["us"] / 1000, 3))
    if "used_after" in figures:
        figures["heap_kept"] = figures["used_after"] - figures["used_before"]
    if not any(line == "@Q" for line in lines):
        die(f"{name} failed:\n" + "\n".join(lines[-25:]))
    first = next(i for i, e in enumerate(events) if e.get("line", "").endswith(" output:"))
    figures["compile_instructions"] = events[first + 1]["insns"] - events[first]["insns"]
    return figures


def profile(fw, events, out):
    """Write instructions per function, and the raw counts behind them."""
    # Each block is [address, instructions in it, times run].
    blocks = next(e["blocks"] for e in events if "profile" in e)
    functions = [
        (a & ~1, name)
        for a, _, kind, name in fw.symbols
        if kind in "tTwW" and not name.startswith("$")
    ]
    addresses = [a for a, _ in functions]
    totals = collections.Counter()
    calls = collections.Counter()
    for pc, size, count in blocks:
        start, name = functions[bisect.bisect_right(addresses, pc) - 1]
        totals[name] += size * count
        calls[name] += count if pc == start else 0
    whole = sum(totals.values())
    with open(f"{out}.txt", "w") as f:
        f.write(
            f"{whole} instructions, by function. An inlined function counts where it was inlined.\n"
        )
        f.write("instructions  share    entered  function\n")
        for name, n in totals.most_common():
            f.write(f"{n:12d} {100 * n / whole:5.1f}% {calls[name]:10d}  {name}\n")
    with gzip.GzipFile(f"{out}.blocks.json.gz", "w", mtime=0) as f:
        f.write(json.dumps(blocks).encode())
    return whole


def measure(options):
    tree = Tree(options.tree, options.toolchain, options.builds)
    names = options.only or ["heap"] + BENCHMARKS + list(PERF_BENCH)
    out = pathlib.Path(options.out)
    out.mkdir(parents=True, exist_ok=True)
    if not options.no_build:
        run(["make", "-s", f"-j{os.cpu_count()}", "-C", tree.path / "mpy-cross"], env=tree.env)
        for board in options.boards:
            print(f"building {board}", file=sys.stderr)
            tree.make(BOARDS[board]["port"], board, jobs=os.cpu_count())
    firmwares = [Firmware(tree, board) for board in options.boards]
    work = pathlib.Path(tempfile.mkdtemp(prefix="smallbench-"))
    emulator = Emulator(options.renode, work)
    with concurrent.futures.ThreadPoolExecutor(options.jobs) as pool:
        print("first boot of each board", file=sys.stderr)
        drives = list(pool.map(lambda fw: formatted_drive(emulator, fw), firmwares))
        programs = {name: program(tree, name) for name in names}
        jobs = []
        for fw, drive in zip(firmwares, drives):
            for name in names:
                flash, spi = with_files(fw, drive, programs[name], work / f"{fw.board}-{name}")
                for repeat in range(options.repeat):
                    job = dict(
                        fw=fw, name=name, repeat=repeat, flash=flash, spi=spi, profile=False
                    )
                    if name == "heap":
                        job["snapshot"] = work / f"{fw.board}-heap-{repeat}"
                        job["snapshot_at"] = "@V used"
                    jobs.append(job)
                for i, shift in enumerate(SHIFTS if options.noise and name != "heap" else ()):
                    # Constants stay for as long as the module, and don't add a global variable.
                    # Short ones are names: they renumber the program's own names, as a name added
                    # to the firmware would, and so change which ones share a lookup cache slot.
                    moved = dict(programs[name])
                    extra = (
                        "".join(f"len('_{n}')\n" for n in range(i)) + f"len(b'{'x' * shift}')\n"
                    )
                    moved["code.py"] = extra.encode() + moved["code.py"]
                    image = with_files(fw, drive, moved, work / f"{fw.board}-{name}-{shift}")
                    jobs.append(
                        dict(
                            fw=fw,
                            name=name,
                            repeat=-shift,
                            flash=image[0],
                            spi=image[1],
                            profile=False,
                        )
                    )
                if options.profile and name != "heap":
                    jobs.append(
                        dict(
                            fw=fw, name=name, repeat="profile", flash=flash, spi=spi, profile=True
                        )
                    )
        # Repeats go to different emulator processes, so that agreement means something.
        order = sorted(jobs, key=lambda j: (str(j["repeat"]), names.index(j["name"])))
        size = min(10, -(-len(order) // options.jobs))
        batches = [order[i : i + size] for i in range(0, len(order), size)]
        print(f"{len(jobs)} runs", file=sys.stderr)
        done = pool.map(lambda x: emulator.run(x[1], f"batch{x[0]}"), enumerate(batches))
        results = {}
        for batch, events in zip(batches, done):
            for job, e in zip(batch, events):
                results[job["fw"].board, job["name"], job["repeat"]] = e

    report = {
        "commit": tree.commit(),
        "compiler": tree.tool("gcc", "--version").splitlines()[0],
        "emulator": run([options.renode, "--version"]).splitlines()[0].strip(),
        "repeats": options.repeat,
        "boards": {},
    }
    differences = 0
    for fw in firmwares:
        figures = {}
        for name in names:
            runs = [
                digest(results[fw.board, name, r], f"{fw.board} {name}")
                for r in range(options.repeat)
            ]
            if name == "heap":
                for r, run_figures in enumerate(runs):
                    ram = (work / f"{fw.board}-heap-{r}.ram").read_bytes()
                    run_figures["free_unrounded"] = fw.free_to_the_byte(ram, run_figures["used"])
            figures[name] = runs[0]
            for other in runs[1:]:
                if other != runs[0]:
                    differences += 1
                    print(
                        f"NOT REPEATABLE: {fw.board} {name}: {runs[0]} then {other}",
                        file=sys.stderr,
                    )
            if options.noise and name != "heap":
                moved = [
                    digest(results[fw.board, name, -shift], f"{fw.board} {name}, {shift} bytes on")
                    for shift in SHIFTS
                ]
                figures[name]["range"] = {
                    key: [min(values), max(values)]
                    for key in ("instructions", "stack", "heap_kept")
                    for values in [[f[key] for f in runs[:1] + moved]]
                }
            if options.profile and name != "heap":
                (out / "profiles").mkdir(exist_ok=True)
                e = results[fw.board, name, "profile"]
                total = profile(fw, e, out / "profiles" / f"{fw.board}-{name}")
                # The emulator's counter and the sum over every block that ran must agree exactly.
                if total != figures[name]["instructions"]:
                    differences += 1
                    print(f"PROFILE DISAGREES: {fw.board} {name}: {total}", file=sys.stderr)
        heap = figures.pop("heap", {})
        report["boards"][fw.board] = {"sizes": fw.sizes, "heap": heap, "benchmarks": figures}
        (out / f"{fw.board}.config.txt").write_text(
            "".join(f"{k} {v}\n" for k, v in sorted(fw.config.items()))
        )
    (out / "results.json").write_text(json.dumps(report, indent=1) + "\n")
    text = table(report)
    (out / "table.md").write_text(text)
    print(text)
    if options.repeat > 1:
        print(
            f"{options.repeat} runs of each benchmark: "
            + ("all identical" if not differences else f"{differences} DIFFER")
        )
    shutil.rmtree(work)
    return 1 if differences else 0


def cell(new, old, unit, span=None):
    if new is None:
        return "–"
    if old is None:
        return f"{new:,}"
    if new == old:
        return f"{new:,} (same)"
    percent = 100 * (new - old) / old if unit == "%" and old else 0
    change = f"{percent:+.1f}%" if abs(percent) >= 0.05 else f"{new - old:+,}"
    noise = " ~" if span and abs(new - old) <= span[1] - span[0] else ""
    return f"{new:,} ({change}{noise})"


def table(report, old=None):
    boards = list(report["boards"])

    def value(source, board, *path):
        v = source["boards"].get(board) if source else None
        for p in path:
            v = v.get(p) if isinstance(v, dict) else None
        return v

    def row(label, path, unit=""):
        cells = (
            cell(
                value(report, b, *path),
                value(old, b, *path),
                unit,
                value(old, b, *path[:-1], "range", path[-1]),
            )
            for b in boards
        )
        return f"| {label} | " + " | ".join(cells) + " |"

    def spread(name, board):
        span = value(report, board, "benchmarks", name, "range", "instructions")
        if not span:
            return "–"
        base = value(report, board, "benchmarks", name, "instructions")
        return " to ".join(f"{100 * (end - base) / base:+.2f}%" for end in span)

    head = lambda title: [
        f"| {title} | " + " | ".join(boards) + " |",
        "|---|" + "---:|" * len(boards),
    ]
    lines = head("Memory, bytes")
    lines += [
        row("Free heap when code.py starts", ("heap", "free")),
        row("The same, to the byte", ("heap", "free_unrounded")),
        row("Largest single object", ("heap", "largest")),
        row("Heap kept by an imported .mpy driver", ("benchmarks", "import_mpy", "heap_kept")),
        row("Nested function calls possible", ("benchmarks", "recursion", "result")),
        row("Fixed RAM (.data + .bss)", ("sizes", "ram_static")),
        row("C stack reserve", ("sizes", "ram_stack")),
        row("Flash used", ("sizes", "flash_used")),
        row("Flash free", ("sizes", "flash_free")),
    ]
    names = list(dict.fromkeys(n for b in boards for n in report["boards"][b]["benchmarks"]))
    if names:
        lines += [""] + head("Instructions")
        lines += [row(n, ("benchmarks", n, "instructions"), "%") for n in names]
        lines += [""] + head("Deepest C stack, bytes")
        lines += [row(n, ("benchmarks", n, "stack")) for n in names]
        if not old and any(spread(n, b) != "–" for n in names for b in boards):
            lines += [""] + head("Instructions when only the layout changes")
            lines += [f"| {n} | " + " | ".join(spread(n, b) for b in boards) + " |" for n in names]
    return "\n".join(lines) + "\n"


def changed_results(old, new):
    """A benchmark must still compute the same thing; only the nesting limit may move."""
    changed = 0
    for board in old["boards"].keys() & new["boards"].keys():
        a, b = (r["boards"][board]["benchmarks"] for r in (old, new))
        for name in sorted((a.keys() & b.keys()) - {"recursion"}):
            if a[name]["result"] != b[name]["result"]:
                changed = 1
                print(
                    f"RESULT CHANGED: {board} {name}: {a[name]['result']} is now {b[name]['result']}"
                )
    return changed


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", help="folder for the results")
    parser.add_argument("--tree", default=HERE.parent, help="CircuitPython checkout to measure")
    parser.add_argument("--toolchain", default=TOOLCHAIN, help="folder with arm-none-eabi-gcc")
    parser.add_argument("--renode", default=RENODE, help="the emulator")
    parser.add_argument("--builds", help="folder for the build output, one subfolder per board")
    parser.add_argument(
        "--no-build", action="store_true", help="measure what is already built there"
    )
    parser.add_argument(
        "--boards", nargs="+", default=list(BOARDS), choices=list(BOARDS), metavar="BOARD"
    )
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="BENCHMARK",
        help="just these benchmarks ('heap' for free memory)",
    )
    parser.add_argument(
        "--repeat", type=int, default=1, help="run each benchmark this many times and compare"
    )
    parser.add_argument(
        "--noise",
        action="store_true",
        help="also run each benchmark with another layout, to see which changes mean nothing",
    )
    parser.add_argument(
        "--profile", action="store_true", help="also save instructions per function"
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=os.cpu_count(),
        help="emulators at once; each needs about 1 GB of memory",
    )
    parser.add_argument(
        "--compare", nargs=2, metavar=("OLD", "NEW"), help="show the change between two results"
    )
    options = parser.parse_args()
    if options.compare:
        old, new = (
            json.loads((pathlib.Path(p) / "results.json").read_text()) for p in options.compare
        )
        for label, report in (("old", old), ("new", new)):
            print(f"{label}: {report['commit']}, {report['compiler']}, {report['emulator']}")
        print()
        print(table(new, old))
        return changed_results(old, new)
    if not options.out:
        parser.error("--out is needed")
    return measure(options)


if __name__ == "__main__":
    sys.exit(main())
