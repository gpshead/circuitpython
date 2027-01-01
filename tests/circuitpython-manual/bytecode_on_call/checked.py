# A module whose functions show that their own bytecode is intact.
from micropython import const

_VERSION = const(1)
VERSION = _VERSION


def add(x):
    return x + _VERSION * 1000 + 10


def multiply(x):
    return x * _VERSION * 1000 + 20


def loop(x):
    for i in range(5):
        x += i * _VERSION * 1000
    return x + 30


def inner(x):
    return [(lambda y: x + y * _VERSION * 1000 + 40)(i) for i in range(4)][3]


def catch(x):
    try:
        raise ValueError(_VERSION * 1000 + 50)
    except ValueError as error:
        return x + error.args[0]


class Thing:
    def __init__(self, x):
        self.x = x + _VERSION * 1000

    def method(self):
        return self.x + 60


def method(x):
    return Thing(x).method()


def expected(x):
    v = VERSION * 1000
    return (x + v + 10, x * v + 20, x + 10 * v + 30, x + 3 * v + 40, x + v + 50, x + v + 60)


FUNCTIONS = (add, multiply, loop, inner, catch, method)
