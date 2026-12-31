# test attribute access on objects with few and with many attributes


class A:
    x = "class"


def names(n):
    return ["attr" + str(i) for i in range(n)]


for n in (1, 2, 4, 12, 17, 28, 29, 30, 40, 80):
    a = A()
    for i in range(n):
        setattr(a, "attr" + str(i), i)
    print(n, [getattr(a, name) for name in names(n)], a.x)

    # missing attributes
    print(hasattr(a, "attr" + str(n)), hasattr(a, "missing"))

    # an instance attribute that hides the class's
    a.x = "instance"
    print(a.x)
    del a.x
    print(a.x)

    # delete some, and change the others
    del a.attr0
    if n >= 12:
        del a.attr5, a.attr6, a.attr11
    for name in names(n):
        if hasattr(a, name):
            setattr(a, name, -getattr(a, name))
    print([getattr(a, name, None) for name in names(n)])

    # add the deleted ones again
    for name in names(n):
        if not hasattr(a, name):
            setattr(a, name, "new")
    print([getattr(a, name) for name in names(n)])
