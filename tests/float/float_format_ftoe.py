# check that "f" always prints all digits, and is never promoted to "e".
# requires: float

# check sign, width, alignment and fill
print("%.2f" % 1.5e35)
print("{:*^+45.1f}".format(1.5e35))
print("{:050.1f}".format(-1.5e35))
print("{:50.40%}".format(0.5))

# check large numbers, with and without decimals
for i in range(25, 39):
    v = float("1e" + str(i))
    for fmt in ("%.0f", "%.1f", "%.2f", "%+.0f", "%F"):
        s = fmt % v
        if "e" in s.lower() or abs(float(s) / v - 1) > 1e-5:
            print("FAIL:", fmt, i, s)

# check many decimals
for v in (0.0, 1.5, 1234.5, 1.5e-10, 1.5e-30, 1.5e30):
    for prec in range(19, 100, 16):
        s = "%.*f" % (prec, v)
        if len(s) - s.find(".") - 1 != prec or abs(float(s) - v) > max(v * 1e-5, 10**-prec):
            print("FAIL:", prec, v, s)
