# smallbench: measure CircuitPython on small boards, without the boards

It builds the real firmware of a board, runs that exact image in the [Renode](https://renode.io)
emulator, and reports free heap, instructions and C stack per benchmark, and flash and RAM use.
Nothing is added to the firmware. Nothing here is part of a firmware change: keep it on its own
branch and point it at other checkouts.

```sh
smallbench/setup.sh                                  # once: pinned compiler and emulator, 2 GB of disk
make -C ports/atmel-samd fetch-port-submodules && make -C ports/stm fetch-port-submodules
smallbench/bench.py --out base                       # build and measure all three boards
smallbench/bench.py --out new --tree ../my-branch    # the same benchmarks on another checkout
smallbench/bench.py --compare base new               # before and after
```

It needs what a CircuitPython build needs, plus `mtools` and about 1 GB of memory for each of four
emulators. On four cores a full run takes about a minute once the firmware is built. Another
checkout needs its own submodules.

| Option | Use |
|---|---|
| `--boards`, `--only` | A subset. `--only heap` gives just the memory figures |
| `--repeat 2` | Runs everything twice, in separate emulators, and fails if anything differs |
| `--noise` | Also runs each benchmark with seven other layouts: the heap shifted, and the program's names renumbered. `--compare` then puts a `~` on changes no bigger than that spread. Use it for the "old" side; it takes about eight times as long |
| `--profile` | Also writes instructions per C function to `profiles/`, and the raw counts per block |
| `--toolchain DIR` | Another compiler (or set `SMALLBENCH_TOOLCHAIN`) |
| `--builds DIR --no-build` | Measure firmware that is already built, in `DIR/<board>/` |

`crosscheck.py` replays the benchmarks in a second emulator, Unicorn, and compares how often every
instruction ran. Run it after changing anything in `renode/`.

## Boards

| Board | Chip | Why |
|---|---|---|
| `trinket_m0` | SAMD21E18, Cortex-M0+, 32 KB RAM | Smallest build: no separate flash chip |
| `feather_m0_express` | SAMD21G18, Cortex-M0+, 32 KB RAM | Full build: `displayio`, audio, 2 MB flash chip |
| `blues_cygnet` | STM32L433, Cortex-M4F, 64 KB RAM | The Cortex-M4F with exactly 64 KB |

To add a board with one of these chips, add a line to `BOARDS` in `bench.py`.

## How it works

`renode/` has a model of each chip, holding only what the firmware waits for. On the first boot the
firmware formats its own CIRCUITPY drive, and a second boot settles it. Each benchmark is then
copied onto a fresh copy of that drive as `code.py`, and the board boots from reset and runs it.
`renode/Probe.cs` watches the function that prints, and takes its figures between the lines
`@B name` and `@E name`.

A benchmark is a file in `benchmarks/` with a function `bench()`. A comment `# files: a/b.mpy` puts
that library from `lib/` on the drive, compiled by the `mpy-cross` of the tree being measured.
`bm_*` come from `tests/perf_bench`. The two Adafruit drivers in `lib/` are from PyPI
(adafruit-circuitpython-bme280 2.6.32 and adafruit-circuitpython-busdevice 5.2.17, MIT license),
with one spelling mistake in a docstring fixed.

## What the numbers mean

- **Instructions are not time.** They leave out flash wait states, load and branch cycles, and the
  caches. Compare a board only with itself.
- On the Cortex-M4F, instructions skipped by an `IT` block count.
- **Counts repeat exactly, but an unrelated change can still move them**, because it shifts where
  things land in the heap, and which names share a slot in the lookup cache of builds that have it.
  `--noise` measures how far: up to a few percent.
- **Free heap moves in steps.** `gc.mem_free()` rounds the RAM that the heap hasn't claimed yet down
  to 1/16 of a power of two, which is 512 bytes on these boards. So 100 saved bytes show up as
  nothing or as 512. The row "The same, to the byte" leaves that rounding out.
- No USB host is attached and I/O completes at once, so interrupt handlers hardly run. The stack
  figures don't include one.
- The version string is held fixed (`CP_VERSION`), so that commits alone don't change the size.
- Flash is for the default language, `en_US`. Some translations are bigger, and must fit too.
