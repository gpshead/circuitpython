# A module that can tell whether its own bytecode and constants are still intact.
VERSION = 1


def text():
    return "the quick brown fox jumps over the lazy dog, and then once more for good measure"


def data():
    return b"\x00\x01\x02\x03 not a name, so it is never interned \xfc\xfd\xfe\xff0123456789"


def total(items, seed):
    for item in items:
        seed = (seed * 33 + item) % 65521
    return seed


def check():
    letters = [ord(c) for c in text()]
    return total(letters, 1) == 48433 and total(data(), 1) == 45610
