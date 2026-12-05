/* Parameterized reproduction of SQLite's old empty-window distinction. */
#include <limits.h>
#include <stdint.h>
#include <stddef.h>

typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;
extern int sqlite3_open(const char *, sqlite3 **);
extern int sqlite3_close(sqlite3 *);
extern int sqlite3_prepare_v2(sqlite3 *, const char *, int, sqlite3_stmt **, const char **);
extern int sqlite3_bind_text(sqlite3_stmt *, int, const char *, int, void (*)(void *));
extern int sqlite3_bind_null(sqlite3_stmt *, int);
extern int sqlite3_step(sqlite3_stmt *);
extern int sqlite3_column_int(sqlite3_stmt *, int);
extern int sqlite3_finalize(sqlite3_stmt *);
enum { SQLITE_OK = 0, SQLITE_ROW = 100, SQLITE_DONE = 101 };

uint64_t bee_window_is_null(uint64_t bind_null, const unsigned char *text, size_t length) {
    sqlite3 *db = 0;
    sqlite3_stmt *stmt = 0;
    uint64_t result = UINT64_MAX;
    if (bind_null > 1 || length > INT_MAX) return result;
    if (sqlite3_open(":memory:", &db) != SQLITE_OK) goto done;
    if (sqlite3_prepare_v2(db,
        "SELECT (group_concat(v) OVER ()) IS NULL FROM (SELECT ?1 AS v)",
        -1, &stmt, 0) != SQLITE_OK) goto done;
    int bound = bind_null ? sqlite3_bind_null(stmt, 1)
        : sqlite3_bind_text(stmt, 1, length == 0 ? "" : (const char *)text,
                            (int)length, 0);
    if (bound != SQLITE_OK || sqlite3_step(stmt) != SQLITE_ROW) goto done;
    int value = sqlite3_column_int(stmt, 0);
    if ((value == 0 || value == 1) && sqlite3_step(stmt) == SQLITE_DONE) result = (uint64_t)value;
done:
    sqlite3_finalize(stmt);
    sqlite3_close(db);
    return result;
}
