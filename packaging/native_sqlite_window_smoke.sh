#!/usr/bin/env bash
# Verify a real same-signature upstream behavior change with an identical adapter.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
sources=$(realpath "${2:?pinned SQLite release directory}")
delivery=$(realpath -m "${3:?output directory}")
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$delivery" "$scratch/source/vendor"
cd "$scratch/source"
cp "$repo"/experiments/sqlite-hive/window/* .
cp "$repo/LICENSE" adapter-license.txt

# Independently observe both upstream results before applying the Bee contract.
for item in 3450100:3045001:1 3460100:3046001:0; do
  IFS=: read -r release version empty <<<"$item"
  library="$sources/$release/libsqlite3.so.0"
  cc -std=c11 -O2 -Wall -Wextra -Werror probe.c adapter.c \
    "$library" -Wl,-rpath,"$sources/$release" -o probe
  observed=$(env -i PATH= ./probe)
  test "$observed" = "$version: $empty 1 0"
  printf '%s\n' "$observed"
done

pin() {
  cp "$sources/$1/libsqlite3.so.0" vendor/libsqlite3.so.0
  cp "$sources/$1/copyright.txt" vendor/sqlite-license.txt
}
pin 3450100
cc -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared adapter.c \
  vendor/libsqlite3.so.0 -Wl,--no-undefined -o adapter.so
if ! readelf -d adapter.so | grep -q 'Shared library: \[libsqlite3.so.0\]'; then
  echo 'fixture did not link to the expected SQLite SONAME' >&2
  exit 1
fi
cat > provider.json <<'JSON'
{"library":"adapter.so","license":"adapter-license.txt","dependency_dir":"vendor","dependency_licenses":{"libsqlite3.so.0":"sqlite-license.txt"},"functions":[{"name":"window_is_null","symbol":"bee_window_is_null","type":"u64_text","arity":2}]}
JSON

base=("$compiler" build-native-hive app.bee --provider sql=provider.json --self-contained)
export BPACK_CACHE="$scratch/build-cache"
adapter=$(sha256sum adapter.so)
"${base[@]}" --examples old-examples.bee -o "$scratch/old"
"$compiler" build-native-hive app.bee --provider sql=provider.json --examples old-examples.bee -o "$scratch/ordinary.hive"
approved=$(sha256sum "$scratch/old")
# An owner can keep just the recovered Hive, not a second executable.
"$compiler" recover "$scratch/old" -o "$scratch/old.hive" --native-snapshot \
  --expect-sha256 "${approved%% *}"
archived=$(sha256sum "$scratch/old.hive")
preflight=("$compiler" build-native-hive app.bee --provider sql=provider.json --check
           --baseline "$scratch/old.hive" --baseline-sha256 "${archived%% *}")
"${preflight[@]}"
"$compiler" export-native "$scratch/old.hive" -o "$scratch/restored"
cmp "$scratch/old" "$scratch/restored"
rm "$scratch/restored"
rm "$scratch/old"
"${base[@]}" --baseline "$scratch/old.hive" -o "$scratch/compatible"
test "$(env -i PATH= BPACK_CACHE="$scratch/compatibility-cache" "$scratch/compatible")" = "$(printf '1\n1\n0')"
"$compiler" export-native "$scratch/old.hive" -o "$scratch/old" --expect-sha256 "${archived%% *}"
pin 3460100
test "$adapter" = "$(sha256sum adapter.so)"
if "${preflight[@]}" >out.log 2>err.log; then
  echo 'preflight accepted the changed SQLite behavior' >&2
  exit 1
fi
grep -F 'E_LIBRARY_BEHAVIOR' err.log
grep -F 'window_is_null' err.log
test "$archived" = "$(sha256sum "$scratch/old.hive")"
if "${base[@]}" --baseline "$scratch/old" -o "$scratch/blocked" >out.log 2>err.log; then
  echo 'the changed upstream behavior was accepted against the old contract' >&2
  exit 1
fi
grep -F 'E_LIBRARY_BEHAVIOR' err.log
grep -F 'window_is_null' err.log
test ! -e "$scratch/blocked"
if "${base[@]}" --baseline "$scratch/old.hive" -o "$scratch/blocked-snapshot" >out.log 2>err.log; then
  echo 'the changed upstream behavior was accepted against the recovered contract' >&2
  exit 1
fi
grep -F 'E_LIBRARY_BEHAVIOR' err.log
grep -F 'window_is_null' err.log
test ! -e "$scratch/blocked-snapshot"
test "$archived" = "$(sha256sum "$scratch/old.hive")"
test "$approved" = "$(sha256sum "$scratch/old")"

# A newly approved consumer can deliberately choose the fixed behavior.
"${base[@]}" --examples new-examples.bee -o "$scratch/new"
"$compiler" recover "$scratch/new" -o "$scratch/new.hive" --native-snapshot
new_archived=$(sha256sum "$scratch/new.hive")
"${base[@]}" --baseline "$scratch/new.hive" --baseline-sha256 "${new_archived%% *}" -o "$scratch/approved-new"
if "${base[@]}" --baseline "$scratch/new.hive" --baseline-sha256 "${archived%% *}" \
  -o "$scratch/wrong-receipt" >out.log 2>err.log; then
  echo 'a different valid baseline was accepted for the old receipt' >&2
  exit 1
fi
grep -F 'E_NATIVE_BASELINE: Hive SHA-256 mismatch' err.log
test ! -e "$scratch/wrong-receipt"
if "${base[@]}" --baseline "$scratch/old.hive" --baseline-sha256 "${archived%% *}" \
  -o "$scratch/changed-with-correct-receipt" >out.log 2>err.log; then
  echo 'changed behavior was accepted for the correctly pinned old baseline' >&2
  exit 1
fi
grep -F 'E_LIBRARY_BEHAVIOR' err.log
test ! -e "$scratch/changed-with-correct-receipt"
cd "$scratch"
rm -rf source

# Read labels only from the two validated snapshots, with no execution cache.
BPACK_CACHE="$scratch/inspection-cache" "$compiler" diff-hive --embedded-native --library-names \
  --expect-before-sha256 "${archived%% *}" --expect-after-sha256 "${new_archived%% *}" \
  old.hive new.hive > names.json
test ! -e "$scratch/inspection-cache"
python3 - "$sources" <<'PY_NAMES'
from hashlib import sha256
import json
from pathlib import Path
import sys

sources = Path(sys.argv[1])
result = json.loads(Path("names.json").read_bytes())["embedded_native"]["library_names"]
def digest(version):
    return sha256((sources / version / "libsqlite3.so.0").read_bytes()).hexdigest()
assert result == [{
    "soname": "libsqlite3.so.0",
    "before_sha256": [digest("3450100")],
    "after_sha256": [digest("3460100")],
}], result
PY_NAMES
# A normal deployment may share one cache between old and new consumers.
# Loading the new snapshot must not replace the old same-SONAME dependency.
runtime_cache="$scratch/shared-runtime-cache"
old=$(env -i PATH= BPACK_CACHE="$runtime_cache" ./old)
new=$(env -i PATH= BPACK_CACHE="$runtime_cache" ./new)
old_after=$(env -i PATH= BPACK_CACHE="$runtime_cache" ./old)
test "$old" = "$(printf '1\n1\n0')"
test "$new" = "$(printf '0\n1\n0')"
test "$old_after" = "$old"
for release in 3450100 3460100; do
  expected=$(sha256sum "$sources/$release/libsqlite3.so.0" | cut -d' ' -f1)
  cached=$(find "$runtime_cache" -type f -name "$expected.so" -print -quit)
  test -n "$cached"
  test "$(sha256sum "$cached" | cut -d' ' -f1)" = "$expected"
done
test "$approved" = "$(sha256sum "$scratch/old")"
cp old "$delivery/window-old"
cp new "$delivery/window-new"
# An operator with only the recovered old Hive can read the original examples
# without loading the app or creating a launch cache.
for artifact in old old.hive ordinary.hive new; do
  digest=$(sha256sum "$artifact" | cut -d' ' -f1)
  BPACK_CACHE="$scratch/inspection-cache" "$compiler" inspect-native-contract "$artifact" > "$artifact.json"
  BPACK_CACHE="$scratch/inspection-cache" "$compiler" inspect-native-contract --expect-sha256 "$digest" "$artifact" > "$artifact.pinned.json"
  cmp "$artifact.json" "$artifact.pinned.json"
done
trusted=$(sha256sum old | cut -d' ' -f1)
if BPACK_CACHE="$scratch/inspection-cache" "$compiler" inspect-native-contract --expect-sha256 "$trusted" new > rejected.json 2> rejected.log; then
  echo "unexpected contract from a different valid delivery" >&2
  exit 1
fi
test ! -s rejected.json
grep 'E_NATIVE_CONTRACT: Hive SHA-256 mismatch:' rejected.log
test ! -e "$scratch/inspection-cache"
cmp old.json old.hive.json
cmp old.json ordinary.hive.json
python3 - "$repo/experiments/sqlite-hive/window" <<'PY_INSPECTION'
import json, sys
from pathlib import Path

fixtures = Path(sys.argv[1])
reports = [json.loads(Path(f"{stage}.json").read_bytes()) for stage in ("old", "new")]
assert reports[0]["application_sha256"] == reports[1]["application_sha256"]
for stage, report in zip(("old", "new"), reports):
    assert report["examples"].encode() == (fixtures / f"{stage}-examples.bee").read_bytes()
PY_INSPECTION
# Compare the sealed inputs with one receipt-pinned command. Matching the
# contract is not a claim that two dependencies behave identically.
compare_contract() {
  BPACK_CACHE="$scratch/inspection-cache" "$compiler" diff-native-contract \
    --expect-before-sha256 "$1" --expect-after-sha256 "$2" "$3" "$4"
}
compare_contract "$trusted" "${archived%% *}" old old.hive > same-contract.json
compare_contract "${archived%% *}" "${new_archived%% *}" old.hive new.hive > changed-contract.json
if compare_contract "${archived%% *}" "${archived%% *}" old.hive new.hive > rejected.json 2> rejected.log; then
  echo "unexpected comparison with a substituted delivery" >&2
  exit 1
fi
test ! -s rejected.json
grep 'E_NATIVE_CONTRACT: after: Hive SHA-256 mismatch:' rejected.log
# The release gate distinguishes a verified change from a failed verification.
gate_contract() {
  BPACK_CACHE="$scratch/inspection-cache" "$compiler" diff-native-contract --require-same \
    --expect-before-sha256 "$1" --expect-after-sha256 "$2" "$3" "$4"
}
gate_contract "$trusted" "${archived%% *}" old old.hive > gated-same.json 2> gate.log
cmp same-contract.json gated-same.json
test ! -s gate.log
status=0
gate_contract "${archived%% *}" "${new_archived%% *}" old.hive new.hive > gated-change.json 2> gate.log || status=$?
test "$status" = 3
cmp changed-contract.json gated-change.json
test ! -s gate.log
status=0
gate_contract "${archived%% *}" "${archived%% *}" old.hive new.hive > gated-error.json 2> gate.log || status=$?
test "$status" = 1
test ! -s gated-error.json
grep 'E_NATIVE_CONTRACT: after: Hive SHA-256 mismatch:' gate.log
test ! -e "$scratch/inspection-cache"
python3 - <<'PY_COMPARE'
from hashlib import sha256
import json
from pathlib import Path

def read(name):
    return json.loads(Path(name + ".json").read_bytes())

def identity(name):
    fields = read(name)
    fields["examples_sha256"] = sha256(fields.pop("examples").encode()).hexdigest()
    return fields

assert read("same-contract") == {
    "same_sealed_contract": True, "before": identity("old"), "after": identity("old"),
}
assert read("changed-contract") == {
    "same_sealed_contract": False, "before": identity("old"), "after": identity("new"),
}
PY_COMPARE
printf 'SQLite upgrade rejected for the old contract; both explicitly approved contracts replayed\n'
