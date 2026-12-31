# Test that str() of a float just above a power of 10 reads back as the same float.
# If pow() is slightly off, such a float may get an extra digit, which isn't printed.
# requires: float

try:
    import struct
except ImportError:
    print("SKIP")
    raise SystemExit

# About 1.00000053e-29 and 1.00000054e-28.
for bits in (0x0F4AD2FF, 0x10FD87BF):
    f = struct.unpack("<f", struct.pack("<I", bits))[0]
    print(hex(bits), float(str(f)) == f, float(str(-f)) == -f)
