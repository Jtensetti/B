# SQLite in a standalone Bee delivery

`packaging/native_sqlite_smoke.sh BVM LIBSQLITE LICENSE [OUT]` builds a Bee client that calls SQLite through a small C adapter. Use a Linux bvm with `bee_native_cabi` and a licensed SQLite 3.38+ shared library with [JSON functions](https://www.sqlite.org/json1.html). The query runs in memory and binds the JSON data separately from its fixed SQL. Only strict JSON with actual integer amounts is accepted.

The test checks the app PID, pins and verifies the SQLite bytes, accepts a compatible adapter replacement, and rejects a changed result before publishing a replacement. No original provider files are present when the approved deliveries run.
