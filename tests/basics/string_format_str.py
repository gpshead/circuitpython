# Test str.format with objects whose text is made by Python code, with and without a format_spec.


class A:
    def __init__(self, value):
        self.value = value

    def __str__(self):
        # formats while the outer format is in progress
        return "<{}|{!r}|{:>3}>".format(self.value, self.value, str(self.value))

    def __repr__(self):
        return "A({!r})".format(self.value)


class Bad:
    def __str__(self):
        raise ValueError("no text")


print("a{}b".format(A(1)))
print("a{!s}b{!r}c".format(A("x"), A("x")))
print("{}{}{}".format(A(A(2)), [A(3)], {"k": A(4)}))
print("{0}{x}{0!r}".format(A(5), x=A(6)))
print("[{:>12}][{!r:<10}]".format(str(A(7)), A(8)))
print("{}{}{}{}".format(None, True, "", ()))
print("{{{}}}".format("text" * 20))

try:
    print("a{}b".format(Bad()))
except ValueError as e:
    print("ValueError", e)
