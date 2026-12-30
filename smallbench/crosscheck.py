#!/usr/bin/env python3
"""Check bench.py's instruction counts against a second emulator, Unicorn (pip install unicorn).

Renode boots the board as usual and saves RAM and registers where a benchmark begins. Unicorn
carries on from there, with no chip model at all, until the benchmark ends. The two must have run
every instruction equally often, apart from two known differences: Unicorn takes no interrupts,
and it doesn't report instructions that an IT block skips. Importing from a separate flash chip can't
be replayed like this, and is left out.

    ./bench.py --out base --profile
    ./crosscheck.py base trinket_m0 [BENCHMARK ...]
"""

import argparse
import collections
import concurrent.futures
import gzip
import json
import os
import pathlib
import sys
import tempfile

import bench
import unicorn
from unicorn import arm_const as arm

REGISTERS = [
    getattr(arm, f"UC_ARM_REG_{r}") for r in [f"R{i}" for i in range(13)] + ["SP", "LR", "PC"]
]
INTERRUPTS = ("SysTick_Handler",)


def listing(fw):
    """Address to mnemonic, for every instruction in the image."""
    code = {}
    for line in fw.tree.tool("objdump", "-d", "--no-show-raw-insn", fw.elf).splitlines():
        parts = line.split("\t")
        if len(parts) > 1 and parts[0].strip().endswith(":") and not parts[1].startswith("."):
            code[int(parts[0].strip()[:-1], 16)] = parts[1].strip()
    return code


def replay(fw, flash, snapshot):
    """Run from the snapshot to the end marker; returns how often each address ran."""
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_THUMB | unicorn.UC_MODE_MCLASS)
    m4 = fw.info["soc"] == "stm32l433"
    uc.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M4 if m4 else arm.UC_CPU_ARM_CORTEX_M0)
    uc.mem_map(fw.soc["flash"], fw.soc["flash_size"])
    uc.mem_write(fw.soc["flash"], flash.read_bytes())
    ram = pathlib.Path(f"{snapshot}.ram").read_bytes()
    uc.mem_map(0x20000000, len(ram))
    uc.mem_write(0x20000000, ram)
    for base, size in ((0x40000000, 0x10100000), (0x60000000, 0x10000), (0xE0000000, 0x100000)):
        uc.mem_map(base, size)  # peripherals are plain memory
    if not m4:
        uc.mem_write(0x41004014, b"\1")  # the flash controller is ready
    if m4:
        uc.reg_write(arm.UC_ARM_REG_C1_C0_2, 0xF << 20)
        uc.reg_write(arm.UC_ARM_REG_FPEXC, 0x40000000)
    for line in open(f"{snapshot}.regs"):
        index, value = map(int, line.split())
        if index < 15:
            uc.reg_write(REGISTERS[index], value)
    counts = collections.Counter()
    ended = []
    prints = fw.address["mp_hal_stdout_tx_strn_cooked"] & ~1

    def on_instruction(uc, address, size, _):
        if address == prints and bytes(uc.mem_read(uc.reg_read(arm.UC_ARM_REG_R0), 3)) == b"@E ":
            ended.append(True)
            uc.emu_stop()
        else:
            counts[address] += 1

    uc.hook_add(unicorn.UC_HOOK_CODE, on_instruction)
    uc.emu_start(prints | 1, 0, timeout=120 * unicorn.UC_SECOND_SCALE)
    if not ended:
        bench.die(f"stopped at {uc.reg_read(arm.UC_ARM_REG_PC):#x} before the end")
    return counts


def compare(fw, code, blocks, counts):
    order = sorted(code)
    index = {a: i for i, a in enumerate(order)}
    renode = collections.Counter()
    for address, size, times in blocks:
        for a in order[index[address] : index[address] + size]:
            renode[a] += times
    conditional = set()
    for i, a in enumerate(order):
        if code[a].startswith("it") and set(code[a][1:]) <= {"t", "e"}:
            conditional.update(order[i + 1 : i + len(code[a])])
    handlers = [
        range(a & ~1, (a & ~1) + size) for a, size, _, name in fw.symbols if name in INTERRUPTS
    ]
    interrupt = skipped = 0
    unexplained = {}
    for a in set(renode) | set(counts):
        difference = renode[a] - counts[a]
        if any(a in r for r in handlers):
            interrupt += difference
        elif a in conditional and difference >= 0:
            skipped += difference
        elif difference:
            unexplained[a] = difference
    return sum(renode.values()), sum(counts.values()), interrupt, skipped, unexplained


def check(options, name, flash, snapshot):
    fw = bench.Firmware(bench.Tree(options.tree, options.toolchain, options.builds), options.board)
    path = options.results / "profiles" / f"{fw.board}-{name}.blocks.json.gz"
    renode, uc, interrupt, skipped, unexplained = compare(
        fw, listing(fw), json.loads(gzip.open(path).read()), replay(fw, flash, snapshot)
    )
    print(
        f"{fw.board} {name}: Renode {renode:,}; Unicorn {uc:,} + skipped {skipped:,} + interrupts {interrupt:,}; "
        f"unexplained: {sum(map(abs, unexplained.values())):,}",
        flush=True,
    )
    return not unexplained


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("results", type=pathlib.Path, help="folder that bench.py --profile wrote")
    parser.add_argument("board", choices=list(bench.BOARDS))
    parser.add_argument("names", nargs="*", metavar="BENCHMARK")
    parser.add_argument("--tree", default=bench.HERE.parent)
    parser.add_argument("--toolchain", default=bench.TOOLCHAIN)
    parser.add_argument("--renode", default=bench.RENODE)
    parser.add_argument("--builds")
    options = parser.parse_args()
    fw = bench.Firmware(bench.Tree(options.tree, options.toolchain, options.builds), options.board)
    names = options.names or list(
        json.loads((options.results / "results.json").read_text())["boards"][options.board][
            "benchmarks"
        ]
    )
    with tempfile.TemporaryDirectory(prefix="crosscheck-") as folder:
        work = pathlib.Path(folder)
        emulator = bench.Emulator(options.renode, work)
        drive = bench.formatted_drive(emulator, fw)
        jobs = []
        if fw.info["fs"][0] == "spi":
            names = [n for n in names if not n.startswith("import_")]
        for name in names:
            flash, spi = bench.with_files(fw, drive, bench.program(fw.tree, name), work / name)
            jobs.append(dict(fw=fw, flash=flash, spi=spi, snapshot=work / f"{name}.snapshot"))
        emulator.run(jobs, "snapshots")
        with concurrent.futures.ProcessPoolExecutor(os.cpu_count()) as pool:
            futures = [
                pool.submit(check, options, name, j["flash"], j["snapshot"])
                for name, j in zip(names, jobs)
            ]
            passed = [f.result() for f in futures]
    print("every count agrees" if all(passed) else "COUNTS DISAGREE")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
