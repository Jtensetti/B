#!/usr/bin/env bash
# Linux engineering control, not a result of the registered maintenance study.
# Run under a network-disabled Linux environment for offline evidence.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
sources=$(realpath "${2:?verified SQLite release directory}")
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd -- "$here/../../.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"
mkdir bee c stage receiver

# Bee's existing test verifies the gate, refuses a changed candidate, and
# independently verifies preserved old bytes before delivering both versions.
bash "$repo/packaging/native_sqlite_window_smoke.sh" "$compiler" "$sources" bee >&2

# C earns the same property with a separate, explicit and fail-closed gate.
# Pin at link time and move an executable into delivery only after comparing
# every contract result. The failed candidate never reaches delivery.
build_c() {
  local release=$1 candidate=$2
  # Cache only the build object; each link and gate runs independently.
  local object="stage/sqlite-$release.o"
  if [[ ! -f "$object" ]]; then
    cc -O2 -c "$sources/$release/sqlite3.c" -o "$object"
  fi
  cc -static -O2 -std=c11 -Wall -Wextra -Werror "$here/control.c" "$here/adapter.c" \
    "$object" -ldl -lm -pthread -o "stage/$candidate"
}
publish_c() {
  local candidate=$1 approved=$2
  if ! env -i PATH= "./stage/$candidate" > stage/observed.txt; then
    rm -f "stage/$candidate" || return 25
    return 24
  fi
  if ! cmp -s "stage/$approved.txt" stage/observed.txt; then
    rm -f "stage/$candidate" || return 25
    return 23
  fi
  mv "stage/$candidate" "c/$candidate" || return 25
}
printf '1\n1\n0\n' > stage/old.txt
printf '0\n1\n0\n' > stage/new.txt
build_c 3450100 old
publish_c old old
old_sha=$(sha256sum c/old)
build_c 3460100 new
rc=0
publish_c new old || rc=$?
test "$rc" = 23
test ! -e c/new
test ! -e stage/new
test "$(sha256sum c/old)" = "$old_sha"
build_c 3460100 new
publish_c new new
cmp stage/new.txt stage/observed.txt

# Only the four shipped executables enter the receiver; no compiler, SQL
# libraries, adapter, or source files are required there.
cp bee/window-old receiver/bee-old
cp bee/window-new receiver/bee-new
cp c/old receiver/c-old
cp c/new receiver/c-new
for program in receiver/c-*; do
  if readelf -d "$program" | grep -q '(NEEDED)'; then
    echo 'C control unexpectedly depends on a shared library' >&2
    exit 1
  fi
done
cc -O2 "$repo/experiments/bee-rust-replacement/meter.c" -o meter
python3 - "$scratch" <<'PY'
import os
from pathlib import Path
import statistics
import subprocess
import sys

root = Path(sys.argv[1])
receiver = root / "receiver"
expected = {"old": b"1\n1\n0\n", "new": b"0\n1\n0\n"}
names = ("bee-old", "c-old", "bee-new", "c-new")
print("implementation,mode,median_wall_ms,min_wall_ms,max_wall_ms,delivery_bytes")
for mode in ("first-use", "cache-reused"):
    samples = {name: [] for name in names}
    for i in range(12):
        # Paired and alternating; first-use resets the app cache, not the OS page cache.
        for name in (names[::-1] if i % 2 else names):
            cache = root / ("fresh-" + name + str(i) if mode == "first-use" else "reused-" + name)
            raw = subprocess.check_output(
                [str(root / "meter"), str(root / "sample"), f"./{name}"],
                cwd=receiver, env={"PATH": "", "BPACK_CACHE": str(cache)}
            )
            if raw != expected[name.split("-")[1]]:
                raise SystemExit(f"receiver contract mismatch: {name}")
            samples[name].append(float((root / "sample").read_text().split()[0]))
    for name in names:
        times = samples[name]
        print(f"{name},{mode},{statistics.median(times):.3f},{min(times):.3f},"
              f"{max(times):.3f},{os.stat(receiver / name).st_size}")
PY
