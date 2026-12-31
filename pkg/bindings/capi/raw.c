#include <stdint.h>
#include <stddef.h>

// The address of the buffer a Blood slice is passed as, so a slice's storage can be shared with C
// instead of copied. Blood passes a `[T]` argument as `(ptr, size_t)`, which matches this signature
// for every element type.
uint64_t plasma_capi_addr(const void *data, size_t len) {
    (void)len;
    return (uint64_t)(uintptr_t)data;
}

static _Thread_local uint32_t last_error;

void plasma_capi_keep_error(uint32_t code) { last_error = code; }

uint32_t plasma_capi_kept_error(void) { return last_error; }
