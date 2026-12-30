# Smoothing, scaling and a little trigonometry, as in motion or audio code.
import math


def bench():
    level = 0.0
    total = 0.0
    for i in range(700):
        x = i * 0.01
        level = level * 0.9 + x * 0.1
        total += math.sin(level) * 2.5 - x / 3.0
    return int(total * 10)
