# This tests that compiling deeply nested source doesn't lead to segfault.
try:
    exec
except NameError:
    print("SKIP")
    raise SystemExit


def f(x):
    return x


# An ordinary amount of nesting works.
exec("print(" + "f(" * 10 + "1" + ")" * 10 + ")")

# Grow step by step, so that boards reach the stack limit before memory runs out.
n = 10
while True:
    n += 10
    try:
        exec("f(" * n + "1" + ")" * n)
    except RuntimeError:
        print("RuntimeError")
        break

# The compiler still works afterwards.
exec("print(f(2))")
