# A module of the size and style that people write themselves, kept as source.
import time

PAGES = 3
_NAMES = ("brightness", "speed", "color")


class Setting:
    """One value that the buttons can change."""

    def __init__(self, name, low, high, value=0):
        self.name = name
        self.low = low
        self.high = high
        self.value = value

    def change(self, amount):
        value = self.value + amount
        if value < self.low:
            value = self.low
        elif value > self.high:
            value = self.high
        changed = value != self.value
        self.value = value
        return changed


class Menu:
    def __init__(self, settings):
        self.settings = settings
        self.page = 0
        self.last_press = time.monotonic()

    @property
    def current(self):
        return self.settings[self.page]

    def press(self, button):
        now = time.monotonic()
        if now - self.last_press < 0.2:
            return False
        self.last_press = now
        if button == "next":
            self.page = (self.page + 1) % len(self.settings)
        elif button == "up":
            return self.current.change(1)
        elif button == "down":
            return self.current.change(-1)
        else:
            raise ValueError("unknown button")
        return True

    def show(self):
        for i, setting in enumerate(self.settings):
            mark = ">" if i == self.page else " "
            print("{} {}: {}".format(mark, setting.name, setting.value))


def default_menu():
    return Menu([Setting(name, 0, 10 * (i + 1)) for i, name in enumerate(_NAMES)])
