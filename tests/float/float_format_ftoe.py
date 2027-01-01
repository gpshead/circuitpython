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
