#!/usr/bin/env bash
# Type-checked Bee -> SQL in-process, with pinned licensed SQLite.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
library=$(realpath "${2:?libsqlite3.so.0 file}")
license=$(realpath "${3:?SQLite license}")
sqlite_hash=$(sha256sum "$library" | cut -d' ' -f1)
output_path=""
if [[ -n ${4:-} ]]; then output_path=$(realpath -m "$4"); fi
upgrade_library="" upgrade_license="" upgrade_output="" upgrade_hash="" coexist_output=""
if [[ -n ${5:-} ]]; then
  upgrade_library=$(realpath "$5")
  upgrade_license=$(realpath "${6:?license for the upgraded SQLite}")
  upgrade_hash=$(sha256sum "$upgrade_library" | cut -d' ' -f1)
  test "$sqlite_hash" != "$upgrade_hash"
  if [[ -n ${7:-} ]]; then upgrade_output=$(realpath -m "$7"); fi
  if [[ -n ${8:-} ]]; then coexist_output=$(realpath -m "$8"); fi
fi
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir "$scratch"/{source,deliver}
cd "$scratch/source"
mkdir vendor
cp "$repo"/experiments/sqlite-hive/{rollup.c,app.bee,examples.bee,coexist.bee} .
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
# Direct SQLite call, without the rollup C adapter.
cat > vendor/completeness.json <<'JSON'
{"library":"libsqlite3.so.0","license":"sqlite-license.txt","functions":[{"name":"complete","symbol":"sqlite3_complete","type":"i32_cstr","arity":1}]}
JSON
cat > complete.bee <<'BEE'
print sqlite.complete("SELECT 'äpple; 🍯'")
print sqlite.complete("SELECT 'äpple; 🍯';")
print sqlite.complete("")
BEE
"$compiler" build-native-hive complete.bee --provider sqlite=vendor/completeness.json --self-contained -o ../deliver/complete
printf 'print sqlite.complete("SELECT 1;\\u0000SELECT 2")\n' > truncated.bee
if "$compiler" build-native-hive truncated.bee --provider sqlite=vendor/completeness.json --self-contained -o ../deliver/truncated >out.log 2>err.log; then
  echo 'native C string unexpectedly allowed truncation' >&2
  exit 1
fi
grep -F 'cannot contain embedded NUL' err.log
test ! -e ../deliver/truncated
cp rollup.so untouched-rollup.so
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
deliveries=(approved compatible)
if [[ -n $upgrade_library ]]; then
  # Only SQLite changes in this candidate, not the C adapter or Bee code.
  mv untouched-rollup.so rollup.so
  mkdir -p legacy/vendor
  cp provider.json rollup.so fixture-license.txt legacy/
  cp vendor/{libsqlite3.so.0,sqlite-license.txt} legacy/vendor/
  cp "$upgrade_library" vendor/libsqlite3.so.0
  cp "$upgrade_license" vendor/sqlite-license.txt
  "${base[@]}" --baseline ../deliver/approved -o ../deliver/upgraded
  test "$baseline" = "$(sha256sum ../deliver/approved)"
  deliveries+=(upgraded)
  # The root and dependency basenames are the same, and adapter bytes are identical.
  cmp legacy/rollup.so rollup.so
  "$compiler" build-native-hive coexist.bee --provider legacy=legacy/provider.json \
    --provider upgraded=provider.json --self-contained -o ../deliver/coexist
fi

cd "$scratch/deliver"
rm -rf ../source
test "$(env -i PATH= BPACK_CACHE="$scratch/cold-complete" ./complete)" = "$(printf '0\n1\n0')"
printf '%s\n' '[{"status":"settled","amount_cents":240},{"status":"pending","amount_cents":5}]' > input.json
for app in "${deliveries[@]}"; do
  env -i PATH= BPACK_CACHE="$scratch/cold-$app" "./$app" <input.json >result.txt &
  child=$!
  wait "$child"
  mapfile -t output <result.txt
  test "${#output[@]}" = 3
  test "${output[0]}" = 240
  test "${output[1]}" -ge 3038000 # JSON built in since SQLite 3.38.
  test "${output[2]}" = "$child"
  expected_hash=$sqlite_hash
  if [[ $app == approved ]]; then original_version=${output[1]}; fi
  if [[ $app == upgraded ]]; then
    expected_hash=$upgrade_hash
    upgraded_version=${output[1]}
    test "$upgraded_version" != "$original_version"
    test -z "$(find "$scratch/cold-$app" -type f -name "$sqlite_hash.so" -print -quit)"
  else
    test "${output[1]}" = "$original_version"
  fi
  cached=$(find "$scratch/cold-$app" -type f -name "$expected_hash.so" -print -quit)
  test -n "$cached"
  test "$(sha256sum "$cached" | cut -d' ' -f1)" = "$expected_hash"
done
if [[ -n $upgrade_library ]]; then
  env -i PATH= BPACK_CACHE="$scratch/cold-coexist" ./coexist <input.json >result.txt &
  child=$!
  wait "$child"
  mapfile -t output <result.txt
  test "${#output[@]}" = 7
  test "${output[0]}" = 240
  test "${output[1]}" = 240
  test "${output[2]}" = "$original_version"
  test "${output[3]}" = "$upgraded_version"
  test "${output[4]}" = "$original_version"
  test "${output[5]}" = "$child"
  test "${output[6]}" = "$child"
  for hash in "$sqlite_hash" "$upgrade_hash"; do
    cached=$(find "$scratch/cold-coexist" -type f -name "$hash.so" -print -quit)
    test -n "$cached"
    test "$(sha256sum "$cached" | cut -d' ' -f1)" = "$hash"
  done
  deliveries+=(coexist)
fi
for bad in '[' '{"status":"settled","amount_cents":240}' \
  '[{"status":"settled","amount_cents":"240"}]' \
  '[{"status":"settled","status":"pending","amount_cents":240}]' \
  '[{"status":"settled","amount_cents":9223372036854775808}]' \
  '[{"status":"settled","amount_cents":true}]' \
  '[{"status":"settled","amount_cents":false}]' \
  "[{status:'settled',amount_cents:240,},]"; do
  printf '%s\n' "$bad" > input.json
  for app in "${deliveries[@]}"; do
    if env -i PATH= BPACK_CACHE="$scratch/cold-$app" "./$app" <input.json >out.log 2>err.log; then
      echo "invalid input was accepted by $app" >&2
      exit 1
    fi
    test ! -s out.log
    grep -q 'E_ASSERT' err.log
  done
done
if [[ -n $output_path ]]; then cp approved "$output_path"; fi
printf 'SQLite %s executed in Bee process; missing library and changed behavior rejected before delivery\n' "$original_version"
if [[ -n $upgrade_library ]]; then
  if [[ -n $upgrade_output ]]; then cp upgraded "$upgrade_output"; fi
  if [[ -n $coexist_output ]]; then cp coexist "$coexist_output"; fi
  printf 'SQLite %s and %s ran behind identical adapter bytes in the same process\n' "$original_version" "$upgraded_version"
  printf 'SQLite %s -> %s: both pinned executables replayed in-process\n' "$original_version" "$upgraded_version"
fi
