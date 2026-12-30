import gc
import os
import time

try:
    opened_before = open("checked.mpy", "r+b")
except OSError:
    opened_before = None  # The drive is writable by the computer, not by Python.

gc.collect()
before = gc.mem_alloc()
import checked

gc.collect()
print("heap kept by the import:", gc.mem_alloc() - before)
print("version", checked.VERSION)


def refused(what, action):
    try:
        action()
    except OSError as error:
        # 13 is EACCES, and 5 is EIO.
        print(what, "refused with", error.args[0])
    else:
        print("FAIL:", what, "worked")


if opened_before:
    refused("write", lambda: open("checked.mpy", "r+b"))
    refused("remove", lambda: os.remove("checked.mpy"))
    refused("write to the file opened before", lambda: opened_before.write(bytes(1024)))

try:
    while True:
        start = time.monotonic()
        while time.monotonic() - start < 1:
            if not checked.check():
                print("CORRUPT")
                raise SystemExit
        print("ok")
finally:
    # A write by the computer waits for this.
    time.sleep(3)
    print("clean-up finished" if checked.check() else "CORRUPT")
