# How deep functions can call each other before the interpreter refuses. It says what a smaller
# C stack or Python stack would take away, so its result matters more than its cost.
def down(n):
    try:
        return down(n + 1)
    except RuntimeError:
        return n


def bench():
    return down(1)
