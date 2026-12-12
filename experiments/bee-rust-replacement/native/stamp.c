#define _POSIX_C_SOURCE 200809L
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

unsigned long stamp(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) abort();
    return now.tv_sec * 1000000000UL + now.tv_nsec;
}

unsigned long process_id(void) {
    return getpid();
}
