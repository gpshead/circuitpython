# Bytearrays, struct and a CRC, as in most drivers.
import struct


def crc8(data):
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def bench():
    buf = bytearray(16)
    t = 0
    for i in range(50):
        struct.pack_into("<BHhI", buf, 0, i, i * 300, -i, i * 70000)
        buf[12] = i
        buf[13:15] = b"\x01\x02"
        a, b, c, d = struct.unpack_from("<BHhI", buf, 0)
        t = (t + a + b + c + d + (buf[1] << 8 | buf[2])) & 0xFFFFFF
        t += crc8(buf[:4])
        t += len(bytes(buf))
    return t
