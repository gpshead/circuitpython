# Allocate short-lived objects until the heap has filled and been collected several times,
# with some long-lived objects in the way.
def bench():
    keep = [[i, str(i)] for i in range(40)]
    n = 0
    for i in range(1200):
        x = [i, i + 1, i + 2, i + 3]
        y = bytearray(24)
        n += len(x) + len(y)
        if i % 100 == 0:
            keep[i // 100] = y
    return n, len(keep)
