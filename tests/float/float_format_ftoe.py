# check a case where rounding was suppressed inappropriately when "f" was
# promoted to "e" for large numbers.
# requires: float

v = 8.888e32
print("%.2f" % v)  # '%.2f' format with e32 becomes '%.2e', expect 8.89e+32.

# check that no zeros are missing next to the numbers where "f" is promoted to "e".
for i in range(25, 36):
    v = float("1e" + str(i))
    for fmt in ("%.0f", "%.1f", "%.2f", "%+.0f"):
        s = fmt % v
        if abs(float(s) / v - 1) > 1e-5:
            print("FAIL:", fmt, i, s)

# check that "f" is not promoted to "e" below 1e32, or below 1e31 with a sign.
for fmt, v in (
    ("%.0f", 9.9e31),
    ("%.1f", 9.9e31),
    ("%.2f", 9.9e31),
    ("%+.0f", 9.9e30),
    ("%.0f", -9.9e30),
):
    s = fmt % v
    if "e" in s or abs(float(s) / v - 1) > 1e-5:
        print("FAIL:", fmt, v, s)
