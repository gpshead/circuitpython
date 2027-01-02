# Imports that stay in flash

Run on a board built with `CIRCUITPY_STORAGE_MAP_IMPORT` and a FAT CIRCUITPY drive.

Compile the module twice, with a different version each time, and keep both files on the computer:

```
mpy-cross checked.py -o checked-1.mpy
sed 's/VERSION = 1/VERSION = 2/' checked.py > version2.py
mpy-cross version2.py -o checked-2.mpy
```

Copy `checked-1.mpy` to CIRCUITPY as `checked.mpy`, and copy `code.py`. The program prints the heap
that the import kept, and then `ok` once a second. It prints `CORRUPT` if the module's code or data
ever changes under it. When it is stopped, it needs 3 seconds to clean up.

| Stage | Action while it prints `ok` | Expect |
| --- | --- | --- |
| 1 | None | `version 1`, and less heap kept than on a build without the setting |
| 2 | Copy `checked-2.mpy` over `CIRCUITPY/checked.mpy` | `clean-up finished`, then the program reloads and prints `version 2` |
| 3 | Copy `checked-1.mpy` over it again, several times in a row with version 2 | The version last copied |
| 4 | Delete `checked.mpy` | `clean-up finished`, then `ImportError` |
| 5 | Copy `checked-1.mpy` back, type Ctrl-C, enter the REPL, `import checked`, copy `checked-2.mpy` over it | The REPL stays usable, and `checked.check()` still returns `True` |
| 6 | Add a `boot.py` with `import storage; storage.remount("/", readonly=False)` and press RESET | `write refused with 13`, `remove refused with 13` and `write to the file opened before refused with 5` |

`CORRUPT` must never appear, and the computer must never report a failed copy.
