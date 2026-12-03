#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <inttypes.h>
#include "direct_zlib_loader.h"

int main(int argc, char **argv) {
    if (argc != 2 && argc != 3) return 2;
    unsigned rounds = argc == 3 ? (unsigned)strtoul(argv[2], NULL, 10) : 1;
    crc32_fn crc = bee_open_crc(argv[1]);
    if (!crc) return 3;
    char *data = NULL;
    size_t capacity = 0;
    ssize_t n = getline(&data, &capacity, stdin);
    if (ferror(stdin)) {
        free(data);
        return 4;
    }
    if (n < 0) n = 0;
    while (n && (data[n-1] == '\r' || data[n-1] == '\n')) --n;
    uint64_t sum = 0;
    for (unsigned i = 0; i < rounds; ++i) {
        sum += bee_crc(crc, (const unsigned char *)data, (size_t)n);
    }
    printf("%" PRIu64 "\n", sum);
    free(data);
    return 0;
}
