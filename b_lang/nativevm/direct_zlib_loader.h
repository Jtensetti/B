#ifndef BEE_EXPERIMENT_ZLIB_LOADER_H
#define BEE_EXPERIMENT_ZLIB_LOADER_H

#include <dlfcn.h>
#include <stdlib.h>

typedef unsigned long (*crc32_fn)(unsigned long, const unsigned char *, size_t);

static inline crc32_fn bee_open_crc(const char *file) {
    void *lib = dlopen(file, RTLD_NOW | RTLD_LOCAL);
    if (!lib) return NULL;
    crc32_fn crc = (crc32_fn)dlsym(lib, "crc32_z");
    if (!crc) dlclose(lib);
    /* On success the library must stay loaded for the process lifetime. */
    return crc;
}

static inline unsigned long bee_crc(crc32_fn crc, const unsigned char *data, size_t len) {
    return crc(0, data, len);
}
#endif
