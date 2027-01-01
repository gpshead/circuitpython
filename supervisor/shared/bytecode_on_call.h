// This file is part of the CircuitPython project: https://circuitpython.org
//
// SPDX-FileCopyrightText: Copyright (c) 2026 Adafruit Industries LLC
//
// SPDX-License-Identifier: MIT

#pragma once

#include "py/emitglue.h"
#include "py/objfun.h"
#include "py/reader.h"

// CIRCUITPY_BYTECODE_ON_CALL leaves the bytecode of imported functions on the CIRCUITPY drive
// until they are called, and drops it again when the heap is full.
//
// While its bytecode is on the drive, the bytecode pointer of a function (or of the raw code that
// it is made from) holds the place on the drive, with the top bit set. No address in the chip's RAM
// or flash may have that bit set. The file can change, so there is also a hash of the bytecode. It
// takes the place of the pointer to the table of inner functions, or is in the first inner function.
static inline bool bytecode_is_on_drive(const void *bytecode) {
    return (intptr_t)bytecode < 0;
}

// The place on the drive of the next byte that reader returns, or 0 if there is none.
uint32_t bytecode_on_call_place(mp_reader_t *reader);

// Frees the bytecode of rc, which was just read from place, if it can be read again later.
// ip is after the signature in its prelude.
void bytecode_on_call_leave(mp_raw_code_t *rc, uint32_t place, size_t len, const byte *ip);

// Returns the bytecode for a new function made from rc.
const byte *bytecode_on_call_make(mp_raw_code_t *rc);

// Reads the bytecode of fun. Raises RuntimeError if it isn't the same as at the import.
void bytecode_on_call_read(mp_obj_fun_bc_t *fun);

// Frees the bytecode of the functions that aren't running. False if there was nothing to free.
bool bytecode_on_call_drop(void);
