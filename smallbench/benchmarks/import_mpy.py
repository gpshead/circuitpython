# Import a sensor driver from .mpy files on the drive, as nearly every project does.
# files: adafruit_bme280/basic.mpy adafruit_bme280/protocol.mpy adafruit_bus_device/i2c_device.mpy
def bench():
    import adafruit_bus_device.i2c_device
    import adafruit_bme280.basic as basic

    return basic.MODE_FORCE
