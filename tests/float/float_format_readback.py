# Test that str() of two floats just above a power of 10 reads back as the same float.
# They are sensitive to a pow() that is slightly off, like the one in the Pico SDK.

try:
    import struct
except ImportError:
    print("SKIP")
    raise SystemExit

# about 1.00000053e-29 and 1.00000054e-28
for bits in (0x0F4AD2FF, 0x10FD87BF):
    f = struct.unpack("<f", struct.pack("<I", bits))[0]
    print(hex(bits), float(str(f)) == f, float(str(-f)) == -f)
