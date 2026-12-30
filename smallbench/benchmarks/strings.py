# Building and taking apart text, as when logging readings or parsing a command.
def bench():
    n = 0
    for i in range(40):
        t = i * 0.37
        a = "Temperature: {:.1f} C, count {}".format(t, i)
        b = "%d,%s,%0.2f" % (i, "ok", t)
        c = f"{i:03d}:{t}"
        parts = b.split(",")
        n += len(a) + len(b) + int(parts[0]) + len(",".join(parts))
        n += len(c.upper().replace(":", "="))
        if a.startswith("Temp") and "count" in a:
            n += a.find("C")
    return n
