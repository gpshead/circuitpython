# How much memory a program has when it starts, measured three ways.
import gc

print("@V free_at_start", gc.mem_free())
gc.collect()
print("@V free", gc.mem_free())
print("@V used", gc.mem_alloc())


# The biggest single object that can be allocated.
def largest():
    low = 0
    high = 65536
    while high - low > 16:
        middle = (low + high) // 2
        try:
            bytearray(middle)
            low = middle
        except MemoryError:
            high = middle
    return low


# Allocate 16-byte tuples until there is no room, which checks mem_free() independently.
def fill():
    chain = None
    n = 0
    try:
        while True:
            chain = (chain, None)
            n += 16
    except MemoryError:
        return n


print("@V largest", largest())
gc.collect()
print("@V filled", fill())
