# Instance attributes, methods, a property and a class constant.
class Counter:
    STEP = 2

    def __init__(self):
        self.count = 0
        self.last = 0

    def update(self, value):
        self.count += self.STEP
        self.last = value

    @property
    def total(self):
        return self.count + self.last


def bench():
    c = Counter()
    t = 0
    for i in range(500):
        c.update(i)
        t = (t + c.total) & 0xFFFF
    return t
