#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
struct scalar_result { int64_t number; const char *text; size_t length; };
extern int bee_scalar(const int64_t *, size_t, struct scalar_result *);
int main(void) {
    const size_t count = 25000;
    int64_t (*rows)[6] = malloc(count * sizeof(*rows));
    if (!rows || fread(rows,sizeof(*rows),count,stdin)!=count || fgetc(stdin)!=EOF) return 1;
    volatile uint64_t hash = 0;
    struct timespec start, end;
    struct scalar_result out;
    if (clock_gettime(CLOCK_MONOTONIC,&start)) return 1;
    for (size_t trial=0; trial<160; ++trial) {
        for (size_t i=0; i<count; ++i) {
            if (!bee_scalar(rows[i],6,&out) || !out.length) return 1;
            hash += (uint64_t)(unsigned char)out.text[0] * 19 + out.length;
        }
    }
    if (clock_gettime(CLOCK_MONOTONIC,&end)) return 1;
    printf("%" PRIu64 " %.6f\n",hash,(end.tv_sec-start.tv_sec)*1e3+(end.tv_nsec-start.tv_nsec)/1e6);
    free(rows);
    return 0;
}
