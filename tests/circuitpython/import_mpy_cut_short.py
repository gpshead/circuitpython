# Test importing a .mpy file that is cut short, for example because the board was unplugged while the
# file was being copied. It must raise an exception wherever the file ends.

import os
import sys

try:
    sys.implementation._mpy
    os.remove
    open
except (AttributeError, NameError):
    print("SKIP")
    raise SystemExit

NAME = "import_mpy_cut_short_mod"

# mpy-cross made this from:
#
#   data = ("two words", b"bytes!", 12, 1.5)
#
#
#   def add(a):
#       def inner(b):
#           return a + b
#
#       return inner
#
#
#   total = add(3)(4)
#
# fmt: off
mpy = (
    b'C\x06\x00\x1f' # version 6, no native code, 31-bit small ints
    b'\x09' # n_qstr
    b'\x01' # n_obj

    b'\x0cmod.py\x00'
    b'\x0f' # "<module>"
    b'\x06add\x00'
    b'\x0ainner\x00'
    b'\x08data\x00'
    b'\x0atotal\x00'
    b'\x02a\x00'
    b'\x0b' # "*"
    b'\x02b\x00'

    b'\x0a\x04' # tuple with 4 items
        b'\x05\x09two words\x00'
        b'\x06\x06bytes!\x00'
        b'\x07\x0212'
        b'\x08\x031.5'

    b'\x81\x54' # 26 bytes, has children, bytecode
        b'\x08\x08\x01\x64\x84\x07\x23\x00\x16\x04\x32\x00\x16\x02\x11\x02\x83\x34\x01\x84\x34\x01\x16\x05\x51\x63'
    b'\x01' # 1 child
        b'\x7c' # 15 bytes, has children, bytecode
            b'\x11\x0b\x02\x06\x60\x20\x65\x00\xb0\x20\x00\x01\xc1\xb1\x63'
        b'\x01' # 1 child
            b'\x60' # 12 bytes, no children, bytecode
                b'\x1a\x0a\x03\x07\x08\x60\x40\x25\x00\xb1\xf2\x63'
)
# fmt: on


def try_import(data):
    with open(NAME + ".mpy", "wb") as f:
        f.write(data)
    try:
        mod = __import__(NAME)
    except Exception as e:
        return repr(e)
    finally:
        os.remove(NAME + ".mpy")
    del sys.modules[NAME]
    return mod.data, mod.total


sys.path.insert(0, "")
last = None
for n in range(len(mpy) + 1):
    result = try_import(mpy[:n])
    if result != last:
        print("from", n, "bytes:", result)
        last = result
