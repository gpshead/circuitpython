# Integer arithmetic on local variables, mostly small ints.
def bench():
    a = 0
    b = 1
    for i in range(2500):
        a = (a + i * 3) & 0xFFFF
        if a > 0x7FFF:
            b ^= a >> 4
        else:
            b += 1
    return a, b
