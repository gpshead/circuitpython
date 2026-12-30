# Checks for regression on MP_QSTR_NULL
def returns_NULL():
    return "NULL"


# CIRCUITPY-CHANGE: names with a zero byte in them, for tests/basics/qstr_find.py
NAME_1 = "A\0B"
NAME_2 = "\0\1"
