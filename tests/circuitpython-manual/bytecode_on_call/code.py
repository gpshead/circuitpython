import gc
import time

import supervisor

supervisor.runtime.autoreload = False  # So that the program goes on after a change.

gc.collect()
before = gc.mem_alloc()
import checked

gc.collect()
print("heap kept by the import:", gc.mem_alloc() - before)
print("version", checked.VERSION)

results = checked.expected(7)
print("change the file now")
time.sleep(20)

for turn in range(3):
    right = changed = 0
    for function, result in zip(checked.FUNCTIONS, results):
        try:
            if function(7) == result:
                right += 1
            else:
                print("WRONG", function)
        except RuntimeError as error:
            changed += 1
            print(error)
    print("right", right, "changed", changed)

    # Fill the heap, so that the bytecode is dropped.
    blocks = []
    try:
        while True:
            blocks.append(bytearray(64))
    except MemoryError:
        blocks = None
print("done")
