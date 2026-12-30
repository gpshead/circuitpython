# The classic project: read a sensor through its driver, turn the reading into colours, and
# fill the buffer for a NeoPixel strip. The I2C bus is a stand-in that answers from a table,
# and the pixel buffer isn't clocked out, because both of those would mostly wait on hardware.
# files: adafruit_bme280/basic.mpy adafruit_bme280/protocol.mpy adafruit_bus_device/i2c_device.mpy
from adafruit_bme280 import basic

REGISTERS = {
    0xD0: b"\x60",
    0x88: b"\x70\x6b\x43\x67\x18\xfc\x7d\x8e\x43\xd6\xd0\x0b\x27\x0b\x8c\x00\xf9\xff\x8c\x3c\xf8\xc6\x70\x17",
    0xA1: b"\x4b",
    0xE1: b"\x6a\x01\x00\x13\x29\x03\x1e",
    0xF3: b"\x00",
    0xFA: b"\x7e\xed\x00",
    0xF7: b"\x65\x5a\xc0",
    0xFD: b"\x6d\x3a",
}


class Bus:
    def try_lock(self):
        return True

    def unlock(self):
        pass

    def writeto(self, address, buffer, *, start=0, end=None):
        self.register = buffer[0] if buffer else 0

    def readfrom_into(self, address, buffer, *, start=0, end=None):
        data = REGISTERS[self.register]
        for i in range(len(buffer)):
            buffer[i] = data[i]

    def writeto_then_readfrom(self, address, out, buffer, **kwargs):
        self.writeto(address, out)
        self.readfrom_into(address, buffer)


class Strip:
    def __init__(self, n, brightness):
        self.buf = bytearray(n * 3)
        self.n = n
        self.brightness = brightness

    def __setitem__(self, i, color):
        r, g, b = color
        i *= 3
        self.buf[i] = int(g * self.brightness)
        self.buf[i + 1] = int(r * self.brightness)
        self.buf[i + 2] = int(b * self.brightness)


def wheel(pos):
    pos &= 255
    if pos < 85:
        return 255 - pos * 3, pos * 3, 0
    if pos < 170:
        pos -= 85
        return 0, 255 - pos * 3, pos * 3
    pos -= 170
    return pos * 3, 0, 255 - pos * 3


sensor = basic.Adafruit_BME280_I2C(Bus())
strip = Strip(10, 0.3)


def bench():
    smooth = 20.0
    t = 0
    for frame in range(8):
        smooth = smooth * 0.8 + sensor.temperature * 0.2
        base = int(smooth * 10) + int(sensor.humidity) + frame * 8
        for i in range(strip.n):
            strip[i] = wheel(base + i * 256 // strip.n)
        t += sum(strip.buf)
    return t, int(smooth * 10)
