#!/usr/bin/env bash
# Drop this file and both frozen .bee files into a bee/ directory beside
# the upstream go/ and rust/ directories. Export BVM or place bvm on PATH.
set -euo pipefail
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
for program in bench-10000 check; do
  "${BVM:-bvm}" build "$program.bee" --edition 0.39-preview --target native -o "$tmp/$program"
done
python3 - "$tmp" <<'PY'
import json
from pathlib import Path
import subprocess
import sys
import time

apps = Path(sys.argv[1])
raw = Path("../sample.txt").read_bytes()
start = time.perf_counter_ns()
checksum = subprocess.check_output([apps / "bench-10000"], input=raw)
elapsed = time.perf_counter_ns() - start
values = json.loads(subprocess.check_output([apps / "check"], input=raw))
if int(checksum) != 10_000 * (len(raw.split(b"\n", 1)[0]) + sum(values)):
    raise SystemExit("full-run checksum mismatch")
print(",".join(map(str, values)), file=sys.stderr)
print(f"{elapsed / 1e9:.9f}", end="")
PY
