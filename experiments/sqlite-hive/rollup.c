#include <limits.h>
#include <stddef.h>
#include <string.h>
#include <unistd.h>

/* Stable SQLite C API subset, used without a build-time development package. */
typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;
extern int sqlite3_open(const char *, sqlite3 **);
extern int sqlite3_close(sqlite3 *);
extern int sqlite3_prepare_v2(sqlite3 *, const char *, int, sqlite3_stmt **, const char **);
extern int sqlite3_bind_text(sqlite3_stmt *, int, const char *, int, void (*)(void *));
extern int sqlite3_step(sqlite3_stmt *);
extern long long sqlite3_column_int64(sqlite3_stmt *, int);
extern int sqlite3_finalize(sqlite3_stmt *);
extern int sqlite3_libversion_number(void);

enum { SQLITE_OK = 0, SQLITE_ROW = 100 };

unsigned long bee_sqlite_version(void) { return (unsigned long)sqlite3_libversion_number(); }
unsigned long bee_sqlite_pid(void) { return (unsigned long)getpid(); }

unsigned long bee_settled(unsigned long zero, const unsigned char *data, size_t length) {
    if (zero || !data || !length || length > 16 * 1024 * 1024 || memchr(data, 0, length))
        return ULONG_MAX;
    sqlite3 *db = NULL;
    sqlite3_stmt *statement = NULL;
    if (sqlite3_open(":memory:", &db) != SQLITE_OK) {
        sqlite3_close(db);
        return ULONG_MAX;
    }
    const char query[] =
        "WITH input AS (SELECT json_valid(?1) AS valid, "
        "CASE WHEN json_valid(?1) THEN ?1 ELSE '[]' END AS doc), "
        "items AS (SELECT value,type FROM input,json_each(doc)), "
        "fields AS (SELECT CASE WHEN type='object' THEN json_extract(value,'$.amount_cents') END AS amount, "
        "CASE WHEN type='object' THEN json_extract(value,'$.status') END AS status, "
        "CASE WHEN type='object' THEN json_type(value,'$.amount_cents') END AS json_amount_type, "
        "CASE WHEN type='object' THEN (SELECT count(*) FROM json_each(items.value) "
        "WHERE key IN ('amount_cents','status')) END AS fields "
        "FROM items) "
        "SELECT CASE WHEN (SELECT valid FROM input) != 1 "
        "OR (SELECT json_type(doc) FROM input) != 'array' OR count(*)>1000000 OR "
        "coalesce(max(CASE WHEN fields IS NOT 2 OR json_amount_type IS NOT 'integer' "
        "OR typeof(amount)!='integer' "
        "OR amount<0 OR amount>1000000000000 OR status IS NULL "
        "OR status NOT IN ('settled','pending') THEN 1 ELSE 0 END),0) != 0 THEN -1 "
        "ELSE coalesce(sum(CASE WHEN status='settled' THEN amount ELSE 0 END),0) END FROM fields";
    unsigned long result = ULONG_MAX;
    if (sqlite3_prepare_v2(db, query, -1, &statement, NULL) == SQLITE_OK &&
        sqlite3_bind_text(statement, 1, (const char *)data, (int)length, NULL) == SQLITE_OK &&
        sqlite3_step(statement) == SQLITE_ROW) {
        const long long amount = sqlite3_column_int64(statement, 0);
        if (amount >= 0) {
            result = (unsigned long)amount;
#ifdef BEE_FIXTURE_DRIFT
            ++result;
#endif
        }
    }
    sqlite3_finalize(statement);
    sqlite3_close(db);
    return result;
}

#ifdef BEE_FIXTURE_EQUIVALENT
unsigned long bee_fixture_marker(void) { return 1; }
#endif
