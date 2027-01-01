# Functions that are read when they are called

Run on a board built with `CIRCUITPY_BYTECODE_ON_CALL`.

Compile the module twice, with a different version each time, and keep both files on the computer:

```
mpy-cross checked.py -o checked-1.mpy
sed 's/const(1)/const(2)/' checked.py > version2.py
mpy-cross version2.py -o checked-2.mpy
```

Copy `checked-1.mpy` to CIRCUITPY as `checked.mpy`, and copy `code.py`. The program imports the
module, waits 20 seconds for a change to the file, and then calls every function three times. In
between it fills the heap, so that the functions are dropped and read again.

Do one of these while it waits, eject the drive or run `sync`, and copy `checked-1.mpy` back before
the next one:

| Action | Expect |
| --- | --- |
| None | `right 6 changed 0` three times, and less heap kept than on a build without the setting |
| Rename `checked.mpy`, or move it to another folder | `right 6 changed 0` three times |
| Copy `checked-2.mpy` over it | `Imported file changed` for at least one function |
| Delete it, and copy other files until the drive is full | The same |
| Replace it by an empty file | `right 6 changed 0`, or `Imported file changed` |
| Reformat the drive | The same |

`WRONG` must never appear, and the program must always get to `done`.

Then remove the line with `autoreload` from `code.py`, and copy `checked-2.mpy` over the file while
the program waits. It has to reload, and to print `version 2` and `right 6 changed 0`.
