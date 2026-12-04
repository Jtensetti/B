#!/usr/bin/env bash
# Build two fixed upstream SQLite releases for the offline compatibility fixture.
set -euo pipefail

output=$(realpath -m "${1:?output directory}")
mkdir -p "$output"
for spec in \
  3450100:0474604df9e1b69a5544295dd046aad954749279780d557da80f44b958100295 \
  3460100:186a1baa476b6d546de155160ca6d30ff7b7e6ee375f0bb6445e1a3d180a7dad; do
  version=${spec%%:*}
  expected=${spec#*:}
  dir="$output/$version"
  mkdir -p "$dir"
  curl -fsSL --retry 2 --max-time 40 "https://www.sqlite.org/2024/sqlite-amalgamation-$version.zip" -o "$dir/source.zip"
  unzip -p "$dir/source.zip" "sqlite-amalgamation-$version/sqlite3.c" > "$dir/sqlite3.c"
  # These SHA3-256 values are published in the matching SQLite release notes.
  python3 - "$dir/sqlite3.c" "$expected" "$dir/copyright.txt" <<'PY'
import hashlib
from pathlib import Path
import sys

source = Path(sys.argv[1])
body = source.read_bytes()
observed = hashlib.sha3_256(body).hexdigest()
if observed != sys.argv[2]:
    raise SystemExit(f"SQLite source does not match the published digest: {observed}")
lines = body.decode("utf-8").splitlines()
start = next(i for i, line in enumerate(lines) if "The author disclaims copyright" in line)
Path(sys.argv[3]).write_text("\n".join(lines[start:start + 6]) + "\n", encoding="utf-8")
PY
  cc -O2 -fPIC -shared "$dir/sqlite3.c" -Wl,-soname,libsqlite3.so.0 \
    -ldl -lm -pthread -o "$dir/libsqlite3.so.0"
done
