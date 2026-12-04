/* Native C control: same adapter, same three calls and byte-for-byte output. */
#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

extern uint64_t bee_window_is_null(uint64_t, const unsigned char *, size_t);

int main(void) {
    for (size_t i = 0; i < 3; ++i) {
        const unsigned char *text = (const unsigned char *)(i == 2 ? "ready" : "");
        uint64_t result = bee_window_is_null(i == 1, text, i == 2 ? 5 : 0);
        if (result > 1 || printf("%" PRIu64 "\n", result) < 0) return 1;
    }
    return fflush(stdout) == EOF;
}
