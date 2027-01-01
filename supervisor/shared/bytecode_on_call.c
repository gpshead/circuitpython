// This file is part of the CircuitPython project: https://circuitpython.org
//
// SPDX-FileCopyrightText: Copyright (c) 2026 Adafruit Industries LLC
//
// SPDX-License-Identifier: MIT

#include "supervisor/shared/bytecode_on_call.h"

#include "extmod/vfs_fat.h"
#include "py/bc0.h"
#include "py/gc.h"
#include "py/runtime.h"
#include "supervisor/filesystem.h"

#if CIRCUITPY_BYTECODE_ON_CALL

// The functions that are running are found on the pystack, and only calls and __name__ read bytecode.
#if !MICROPY_ENABLE_PYSTACK || MICROPY_PY_THREAD || MICROPY_STACKLESS || MICROPY_PY_FUNCTION_ATTRS_CODE || MICROPY_PY_SYS_SETTRACE
#error "CIRCUITPY_BYTECODE_ON_CALL can't be used with these settings"
#endif

#define ON_DRIVE ((uintptr_t)INTPTR_MIN)
// Set the second time that the bytecode is needed. Then it is read for good, so a program that
// fills the heap doesn't read the same functions over and over.
#define KEEP (ON_DRIVE >> 1)
// The function has inner functions.
#define HAS_CHILDREN (ON_DRIVE >> 2)
#define PLACE_MASK (HAS_CHILDREN - 1)

// The size of a function on the drive takes two bytes, together with its three flag bits.
#define MAX_LEN (1 << 11)
// A shorter one takes only one block of the heap.
#define MIN_LEN (17)

// Bytecode that can be dropped.
typedef struct _loaded_bytecode_t {
    struct _loaded_bytecode_t *next;
    mp_obj_fun_bc_t *fun;
    const byte *place; // for fun->bytecode, when this is dropped
    byte bytecode[];
} loaded_bytecode_t;

MP_REGISTER_ROOT_POINTER(struct _loaded_bytecode_t *loaded_bytecode);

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

void bytecode_on_call_leave(mp_raw_code_t *rc, uint32_t place, size_t len, const byte *ip) {
    // A generator can be suspended, and then nothing shows that its bytecode is in use.
    if (place == 0 || len < MIN_LEN || len >= MAX_LEN || rc->is_generator) {
        return;
    }
    MP_BC_PRELUDE_SIZE_DECODE(ip);
    ip += n_info + n_cell;
    uintptr_t on_drive = ON_DRIVE | place;
    if (*ip == MP_BC_LOAD_NAME) {
        // The body of a class, the only code that starts by loading a name. It runs only once.
        on_drive |= KEEP;
    }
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

// Returns a new block of memory with the bytecode at the given offset.
static byte *read_bytecode(const void *on_drive, mp_raw_code_t *const *children, size_t offset) {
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
        byte *mem = m_malloc(offset + len);
        if (f_read(&fp, mem + offset, len, &n) == FR_OK && n == len &&
            hash_bytecode(mem + offset, len) == hash) {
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
            rc->fun_data = bytecode = read_bytecode(bytecode, rc->children, 0);
        } else {
            rc->fun_data = (void *)((uintptr_t)bytecode | KEEP);
        }
    }
    return bytecode;
}

void bytecode_on_call_read(mp_obj_fun_bc_t *fun) {
    if ((uintptr_t)fun->bytecode & KEEP) {
        fun->bytecode = read_bytecode(fun->bytecode, fun->child_table, 0);
        return;
    }
    loaded_bytecode_t *loaded = (void *)read_bytecode(fun->bytecode, fun->child_table, sizeof(loaded_bytecode_t));
    loaded->next = MP_STATE_VM(loaded_bytecode);
    loaded->fun = fun;
    loaded->place = fun->bytecode;
    MP_STATE_VM(loaded_bytecode) = loaded;
    fun->bytecode = loaded->bytecode;
}

static bool is_running(mp_obj_fun_bc_t *fun) {
    // The mp_code_state_t of a running function has a pointer to it.
    for (void **p = (void *)MP_STATE_THREAD(pystack_start); p < (void **)(void *)MP_STATE_THREAD(pystack_cur); p++) {
        if (*p == fun) {
            return true;
        }
    }
    return false;
}

bool bytecode_on_call_drop(void) {
    bool dropped = false;
    loaded_bytecode_t **link = &MP_STATE_VM(loaded_bytecode);
    while (*link != NULL) {
        loaded_bytecode_t *loaded = *link;
        if (is_running(loaded->fun)) {
            link = &loaded->next;
            continue;
        }
        loaded->fun->bytecode = (void *)((uintptr_t)loaded->place | KEEP);
        *link = loaded->next;
        gc_free(loaded);
        dropped = true;
    }
    return dropped;
}

#endif // CIRCUITPY_BYTECODE_ON_CALL
