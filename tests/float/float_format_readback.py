# Test that str() of two floats just above a power of 10 reads back as the same float.
# They are sensitive to a pow() that is slightly off, like the one in the Pico SDK.

try:
    import struct
except ImportError:
    print("SKIP")
    raise SystemExit

# about 1.00000053e-29 and 1.00000054e-28
for bits in (0x0F4AD2FF, 0x10FD87BF):
    for sign in (0, 0x80000000):
        f = struct.unpack("<f", struct.pack("<I", bits | sign))[0]
        print(hex(bits | sign), float(str(f)) == f)
