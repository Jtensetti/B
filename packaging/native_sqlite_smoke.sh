#!/usr/bin/env bash
# Type-checked Bee -> SQL in-process, with pinned licensed SQLite.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
library=$(realpath "${2:?libsqlite3.so.0 file}")
license=$(realpath "${3:?SQLite license}")
sqlite_hash=$(sha256sum "$library" | cut -d' ' -f1)
output_path=""
if [[ -n ${4:-} ]]; then output_path=$(realpath -m "$4"); fi
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir "$scratch"/{source,deliver}
cd "$scratch/source"
mkdir vendor
cp "$repo"/experiments/sqlite-hive/{rollup.c,app.bee,examples.bee} .
cp "$repo/LICENSE" fixture-license.txt
cp "$library" vendor/libsqlite3.so.0
cp "$license" vendor/sqlite-license.txt

cc -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared rollup.c vendor/libsqlite3.so.0 -Wl,--no-undefined -o rollup.so
if ! readelf -d rollup.so | grep -q 'Shared library: \[libsqlite3.so.0\]'; then
  echo 'fixture did not link to the expected SQLite SONAME' >&2
  exit 1
fi
cat > provider.json <<'JSON'
{"library":"rollup.so","license":"fixture-license.txt","dependency_dir":"vendor","dependency_licenses":{"libsqlite3.so.0":"sqlite-license.txt"},"functions":[{"name":"total","symbol":"bee_settled","type":"u64_text","arity":2},{"name":"version","symbol":"bee_sqlite_version","type":"u64","arity":0},{"name":"process_id","symbol":"bee_sqlite_pid","type":"u64","arity":0}]}
JSON

base=("$compiler" build-native-hive app.bee --provider sql=provider.json --self-contained)
export BPACK_CACHE="$scratch/build-cache"
mv vendor/libsqlite3.so.0 hidden.so
if "${base[@]}" -o ../deliver/borrowed >out.log 2>err.log; then
  echo 'build borrowed SQLite from the host' >&2
  exit 1
fi
test ! -e ../deliver/borrowed
grep -F 'expected a regular file in dependency_dir: libsqlite3.so.0' err.log
mv hidden.so vendor/libsqlite3.so.0
"${base[@]}" --examples examples.bee -o ../deliver/approved
baseline=$(sha256sum ../deliver/approved)
cc -DBEE_FIXTURE_DRIFT -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared rollup.c vendor/libsqlite3.so.0 -Wl,--no-undefined -o rollup.so
if "${base[@]}" --baseline ../deliver/approved -o ../deliver/candidate >out.log 2>err.log; then
  echo 'changed SQL contract was accepted' >&2
  exit 1
fi
grep -F 'E_LIBRARY_BEHAVIOR' err.log || { cat err.log >&2; exit 1; }
test ! -e ../deliver/candidate
test "$baseline" = "$(sha256sum ../deliver/approved)"
cc -DBEE_FIXTURE_EQUIVALENT -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared rollup.c vendor/libsqlite3.so.0 -Wl,--no-undefined -o rollup.so
"${base[@]}" --baseline ../deliver/approved -o ../deliver/compatible
compatible=$(sha256sum ../deliver/compatible)
test "${baseline%% *}" != "${compatible%% *}"

cd "$scratch/deliver"
rm -rf ../source
printf '%s\n' '[{"status":"settled","amount_cents":240},{"status":"pending","amount_cents":5}]' > input.json
for app in approved compatible; do
  env -i PATH= BPACK_CACHE="$scratch/cold-$app" "./$app" <input.json >result.txt &
  child=$!
  wait "$child"
  mapfile -t output <result.txt
  test "${#output[@]}" = 3
  test "${output[0]}" = 240
  test "${output[1]}" -ge 3038000 # JSON built in since SQLite 3.38.
  test "${output[2]}" = "$child"
  cached=$(find "$scratch/cold-$app" -type f -name "$sqlite_hash.so" -print -quit)
  test -n "$cached"
  test "$(sha256sum "$cached" | cut -d' ' -f1)" = "$sqlite_hash"
done
for bad in '[' '{"status":"settled","amount_cents":240}' \
  '[{"status":"settled","amount_cents":"240"}]' \
  '[{"status":"settled","status":"pending","amount_cents":240}]' \
  '[{"status":"settled","amount_cents":9223372036854775808}]' \
  '[{"status":"settled","amount_cents":true}]' \
  '[{"status":"settled","amount_cents":false}]' \
  "[{status:'settled',amount_cents:240,},]"; do
  printf '%s\n' "$bad" > input.json
  if env -i PATH= BPACK_CACHE="$scratch/cold-approved" ./approved <input.json >out.log 2>err.log; then
    echo 'invalid input was accepted' >&2
    exit 1
  fi
  test ! -s out.log
  grep -q 'E_ASSERT' err.log
done
if [[ -n $output_path ]]; then cp approved "$output_path"; fi
printf 'SQLite %s executed in Bee process; missing library and changed behavior rejected before delivery\n' "${output[1]}"
