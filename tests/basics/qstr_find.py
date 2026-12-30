# Test that names made at run time are found among the names built into the interpreter.

import builtins


def rebuild(name):
    return "".join(list(name))


# every attribute can be found by a name made at run time
for obj in (builtins, str, bytes, int, list, dict, tuple):
    print(all(hasattr(obj, rebuild(name)) for name in dir(obj)))

# names that are nearly the same are not found
for name in ("ab", "abss", "abr", "zi", "zipp", "ziq", "zip\0", "Zip", "0", "~", "\x7f", "\xff"):
    print(hasattr(builtins, rebuild(name)))


# special methods work when their names are made at run time
class A:
    pass


for name in ("add", "contains", "eq", "ge", "getitem", "gt", "le", "lt", "mul", "sub", "xor"):
    setattr(A, rebuild("__" + name + "__"), lambda self, other, name=name: name)

a = A()
print(a + 1, 1 in a, a == 1, a >= 1, a[1], a > 1, a <= 1, a < 1, a * 1, a - 1, a ^ 1)

for name in ("call", "hash", "len", "neg", "str"):
    value = "text" if name == "str" else 5
    setattr(A, rebuild("__" + name + "__"), lambda self, value=value: value)

print(a(), hash(a), len(a), -a, str(a))

# names with a zero byte in them (the unix coverage build has "A\0B" and "\0\1" built in)
for name in ("A\0A", "A\0B", "A\0C", "A\0", "\0\0", "\0\1", "\0\2", "\0"):
    print([ord(c) for c in rebuild(name)])

# C code that compares a name by its address
print((1).to_bytes(2, rebuild("little")), int.from_bytes(b"\x00\x01", rebuild("big")))
