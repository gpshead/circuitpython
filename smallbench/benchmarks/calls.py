# Function calls: positional, default, keyword, *args, a closure, a builtin and recursion.
def plain(a, b):
    return a + b


def default(a, b=2, c=3):
    return a + b + c


def star(*args):
    return len(args)


def make(n):
    def add(x):
        return x + n

    return add


def fib(n):
    return n if n < 2 else fib(n - 1) + fib(n - 2)


def bench():
    add = make(5)
    t = 0
    for i in range(250):
        t += plain(i, 1)
        t += default(i)
        t += default(i, c=4)
        t += star(i, t, 3)
        t += add(i)
        t += abs(-i)
    return t, fib(12)
