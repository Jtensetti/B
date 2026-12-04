#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <inttypes.h>
extern int sqlite3_libversion_number(void);
extern uint64_t bee_window_is_null(uint64_t, const unsigned char *, size_t);
int main(void) {
    printf("%d: %" PRIu64 " %" PRIu64 " %" PRIu64 "\n",
           sqlite3_libversion_number(),
           bee_window_is_null(0,(const unsigned char *)"",0),
           bee_window_is_null(1,(const unsigned char *)"",0),
           bee_window_is_null(0,(const unsigned char *)"ready",5));
}
