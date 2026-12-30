# Dictionaries, lists, tuples, comprehensions and a sort.
def bench():
    d = {}
    for i in range(300):
        k = (i * 7) % 40
        d[k] = d.get(k, 0) + 1
    names = {"red": 1, "green": 2, "blue": 3, "white": 4}
    t = 0
    for i in range(100):
        t += names["green"] + names["white"]
        if "black" in names:
            t += 1
    items = []
    for i in range(150):
        items.append((i * 37) % 101)
    squares = [v * v for v in items if v & 1]
    items.sort()
    for i, v in enumerate(items):
        t += i * v
    for k, v in d.items():
        t += k * v
    return t, sum(squares), len(items)
