#include <inttypes.h>
#include <json-c/json.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static struct json_object *read_invoices(void) {
    size_t capacity = 65536, n = 0;
    char *data = malloc(capacity);
    if (!data) return NULL;
    for (;;) {
        size_t used = fread(data + n, 1, capacity - n, stdin);
        if (!used) break;
        n += used;
        if (n == capacity) {
            if (capacity > INT_MAX / 2) {
                free(data);
                return NULL;
            }
            capacity *= 2;
            char *larger = realloc(data, capacity);
            if (!larger) {
                free(data);
                return NULL;
            }
            data = larger;
        }
    }
    struct json_tokener *parser = json_tokener_new();
    if (!parser || ferror(stdin)) {
        if (parser) json_tokener_free(parser);
        free(data);
        return NULL;
    }
    json_tokener_set_flags(parser, JSON_TOKENER_STRICT | JSON_TOKENER_VALIDATE_UTF8);
    struct json_object *rows = json_tokener_parse_ex(parser, data, (int)n);
    if (json_tokener_get_error(parser) != json_tokener_success ||
        json_tokener_get_parse_end(parser) != n) {
        json_object_put(rows);
        rows = NULL;
    }
    json_tokener_free(parser);
    free(data);
    return rows;
}

static int rollup(struct json_object *rows) {
    if (!json_object_is_type(rows, json_type_array)) return 0;
    size_t n = json_object_array_length(rows);
    if (n > 1000000) return 0;
    int64_t settled = 0, pending = 0;
    size_t count = 0;
    for (size_t i = 0; i < n; ++i) {
        struct json_object *row = json_object_array_get_idx(rows, i);
        struct json_object *amount, *state;
        if (!json_object_is_type(row, json_type_object) ||
            !json_object_object_get_ex(row, "amount_cents", &amount) ||
            !json_object_is_type(amount, json_type_int) ||
            !json_object_object_get_ex(row, "status", &state) ||
            !json_object_is_type(state, json_type_string) ||
            json_object_get_string_len(state) != 7) return 0;
        int64_t cents = json_object_get_int64(amount);
        if (cents < 0 || cents > 1000000000000LL) return 0;
        const char *status = json_object_get_string(state);
        if (!memcmp(status, "settled", 7)) {
            ++count;
            settled += cents;
        } else if (!memcmp(status, "pending", 7)) {
            pending += cents;
        } else {
            return 0;
        }
    }
    return printf("{\"rows\":%zu,\"settled_count\":%zu,\"settled_cents\":%" PRId64
                  ",\"pending_count\":%zu,\"pending_cents\":%" PRId64 "}\n",
                  n, count, settled, n - count, pending) > 0;
}

int main(void) {
    struct json_object *rows = read_invoices();
    int ok = rollup(rows);
    json_object_put(rows);
    if (!ok) fputs("invalid invoice input or output\n", stderr);
    return ok ? 0 : 1;
}
