# test attribute lookup, addition and deletion on objects with few and with many attributes

try:
    delattr
except NameError:
    print("SKIP")
    raise SystemExit


class A:
    x = "class"


def names(n):
    return ["attr%d" % i for i in range(n)]


for n in (1, 4, 12, 17, 30, 40, 80):
    a = A()
    for i, name in enumerate(names(n)):
        setattr(a, name, i)
    print(n, sum(getattr(a, name) for name in names(n)), a.x)

    # missing attributes
    print(hasattr(a, "attr%d" % n), hasattr(a, "missing"))

    # change some, delete some
    for i, name in enumerate(names(n)):
        if i % 3 == 0:
            delattr(a, name)
        elif i % 3 == 1:
            setattr(a, name, -i)
    print([getattr(a, name, None) for name in names(n)])

    # an instance attribute that hides the class's
    a.x = "instance"
    print(a.x)
    del a.x
    print(a.x)

    # add the deleted ones again
    for i, name in enumerate(names(n)):
        if i % 3 == 0:
            setattr(a, name, i * 2)
    print([getattr(a, name) for name in names(n)])
