// This file is part of the CircuitPython project: https://circuitpython.org
//
// SPDX-FileCopyrightText: Copyright (c) 2026 Adafruit Industries LLC
//
// SPDX-License-Identifier: MIT

#include "supervisor/shared/bytecode_on_call.h"

#include "extmod/vfs_fat.h"
#include "py/runtime.h"
#include "supervisor/filesystem.h"

// Only calls and __name__ read bytecode.
#if MICROPY_STACKLESS || MICROPY_PY_FUNCTION_ATTRS_CODE || MICROPY_PY_SYS_SETTRACE
#error "CIRCUITPY_BYTECODE_ON_CALL can't be used with these settings"
#endif

#define ON_DRIVE ((uintptr_t)INTPTR_MIN)
// Set when a function was made before. The next one reads the bytecode, and shares it with later ones.
#define KEEP (ON_DRIVE >> 1)
// The function has inner functions.
#define HAS_CHILDREN (ON_DRIVE >> 2)
#define PLACE_MASK (HAS_CHILDREN - 1)

// The size of a function on the drive takes two bytes, together with its three flag bits.
#define MAX_LEN (1 << 11)
// A shorter one takes only one block of the heap.
#define MIN_LEN (17)

// FNV-1a
static uint32_t hash_bytecode(const byte *bytecode, size_t len) {
    uint32_t hash = len;
    while (len--) {
        hash = (hash ^ *bytecode++) * 16777619;
    }
    return hash;
}

static uint32_t cluster_size(FATFS *fs) {
    return fs->csize * FF_MIN_SS;
}

uint32_t bytecode_on_call_place(mp_reader_t *reader) {
    size_t unread;
    mp_obj_t file = mp_reader_vfs_file(reader, &unread);
    if (file == MP_OBJ_NULL || !mp_obj_is_type(file, &mp_type_vfs_fat_fileio)) {
        return 0;
    }
    FIL *fp = &((pyb_file_obj_t *)MP_OBJ_TO_PTR(file))->fp;
    FATFS *fs = fp->obj.fs;
    if (fs->drv != filesystem_circuitpy()) {
        return 0;
    }
    // The place is a cluster and an offset in it, so it stays right when the file is moved.
    uint32_t offset = f_tell(fp) & (cluster_size(fs) - 1);
    uint32_t place = fp->clust * cluster_size(fs) + offset - unread;
    // fp->clust has the last byte that was read. Give up if unread bytes are in the one before.
    return offset < unread || offset == 0 || place > PLACE_MASK ? 0 : place;
}

void bytecode_on_call_leave(mp_raw_code_t *rc, uint32_t place, size_t len) {
    // Calling a generator function doesn't read its bytecode from the drive.
    if (place == 0 || len < MIN_LEN || len >= MAX_LEN || rc->is_generator) {
        return;
    }
    uintptr_t on_drive = ON_DRIVE | place;
    uint32_t hash = hash_bytecode(rc->fun_data, len);
    if (rc->children != NULL) {
        on_drive |= HAS_CHILDREN;
        rc->children[0]->parent_hash = hash;
    } else {
        rc->children = (mp_raw_code_t **)(uintptr_t)hash;
    }
    m_del(byte, (byte *)rc->fun_data, len);
    rc->fun_data = (void *)on_drive;
}

// Returns a new block of memory with the bytecode.
static byte *read_bytecode(const void *on_drive, mp_raw_code_t *const *children) {
    FATFS *fs = &filesystem_circuitpy()->fat.fatfs;
    uint32_t place = (uintptr_t)on_drive & PLACE_MASK;
    uint32_t hash = (uintptr_t)on_drive & HAS_CHILDREN ? children[0]->parent_hash : (uintptr_t)children;
    // As if a file started at the cluster. FatFs finds the next one if the bytecode goes on there.
    FIL fp = {
        .obj = { .fs = fs, .id = fs->id, .sclust = place / cluster_size(fs), .objsize = UINT32_MAX },
        .flag = FA_READ,
    };
    f_lseek(&fp, place & (cluster_size(fs) - 1));
    byte size[2];
    UINT n;
    if (f_read(&fp, size, sizeof(size), &n) == FR_OK && n == sizeof(size)) {
        size_t len = (size[0] & 0x7f) << 4 | size[1] >> 3;
        byte *mem = m_malloc(len);
        if (f_read(&fp, mem, len, &n) == FR_OK && n == len && hash_bytecode(mem, len) == hash) {
            return mem;
        }
    }
    mp_raise_RuntimeError(MP_ERROR_TEXT("Imported file changed"));
}

const byte *bytecode_on_call_make(mp_raw_code_t *rc) {
    const byte *bytecode = rc->fun_data;
    if (bytecode_is_on_drive(bytecode)) {
        if ((uintptr_t)bytecode & KEEP) {
            // Functions that are made again and again share the bytecode.
            rc->fun_data = bytecode = read_bytecode(bytecode, rc->children);
        } else {
            rc->fun_data = (void *)((uintptr_t)bytecode | KEEP);
        }
    }
    return bytecode;
}

void bytecode_on_call_read(mp_obj_fun_bc_t *fun) {
    fun->bytecode = read_bytecode(fun->bytecode, fun->child_table);
}
