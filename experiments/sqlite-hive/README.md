# SQLite in a standalone Bee delivery

`packaging/native_sqlite_smoke.sh BVM LIBSQLITE LICENSE [OUT]` builds a Bee client that calls SQLite through a small C adapter. Use a Linux bvm with `bee_native_cabi` and a licensed SQLite 3.38+ shared library with [JSON functions](https://www.sqlite.org/json1.html). The query runs in memory and binds the JSON data separately from its fixed SQL. Only strict JSON with actual integer amounts is accepted.

The test checks the app PID, pins and verifies the SQLite bytes, accepts a compatible adapter replacement, and rejects a changed result before publishing a replacement. No original provider files are present when the approved deliveries run.

CI also qualifies an actual SQLite 3.45.1 → 3.46.1 replacement using the unchanged adapter. It checks both pinned versions in offline containers after removing the host SQLite. The versions are historical test fixtures, not a deployment recommendation.

The same test runs both releases side by side in one Bee process, with identical adapter bytes and the same SQLite SONAME. This tests old/new data replay side by side; it is not an unlimited plugin count guarantee.

A separate [upstream compatibility case](https://www.sqlite.org/releaselog/3_46_1.html) verifies that the same adapter observes NULL versus empty text differently for windowed `group_concat`. Bee rejects the new library for the old examples but runs both explicitly approved contracts offline.
