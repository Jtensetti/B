#!/usr/bin/env bash
# Linux amd64 and arm64: two installed upstream libraries become explicit Hive inputs.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
launcher=$(realpath "${2:?portable Bee launcher}")
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"
mkdir source clean
cd source
case "$(uname -m)" in
  x86_64) arch=amd64; multiarch=x86_64-linux-gnu; foreign_machine='\267\000' ;;
  aarch64) arch=arm64; multiarch=aarch64-linux-gnu; foreign_machine='\076\000' ;;
  *) echo 'native ABI smoke requires Linux amd64 or arm64' >&2; exit 1 ;;
esac
cp -L "/lib/$multiarch/libz.so.1" "/lib/$multiarch/libm.so.6" .
cp /usr/share/doc/zlib1g/copyright license-zlib.txt
cp /usr/share/doc/libc6/copyright license-libm.txt
printf 'int given(int x) { return x; }\n' > scalar.c
cc -fPIC -shared scalar.c -o scalar.so
printf 'Generated test fixture.\n' > license-fixture.txt
cat > scalar.json <<'JSON'
{"library":"scalar.so","license":"license-fixture.txt","functions":[{"name":"given","symbol":"given","type":"i32","arity":1}]}
JSON
cat > zlib.json <<'JSON'
{"library":"libz.so.1","license":"license-zlib.txt","functions":[{"name":"flags","symbol":"zlibCompileFlags","type":"u64","arity":0}]}
JSON
cat > math.json <<'JSON'
{"library":"libm.so.6","license":"license-libm.txt","functions":[{"name":"cos","symbol":"cos","type":"f64","arity":1},{"name":"hypot","symbol":"hypot","type":"f64","arity":2}]}
JSON
command=("$compiler" build-native-hive app.bee --provider scalar=scalar.json --provider maths=math.json --provider compression=zlib.json)

expect_fail() {
  local error=$1 output=$2
  shift 2
  if "$@" >stdout.log 2>stderr.log; then
    echo "expected command to fail: $*" >&2
    exit 1
  fi
  grep -F "$error" stderr.log
  test ! -e "$output"
}
printf 'print scalar.given(1000)\n' > app.bee
printf '{}\n' > app.bee.api-lock.json
expect_fail E_API_CONTRACT locked.hive "${command[@]}" -o locked.hive
rm app.bee.api-lock.json
printf '[language]\nedition = "0.37"\n' > b.toml
expect_fail E_EDITION old-edition.hive "${command[@]}" -o old-edition.hive
printf '[language]\nedition = "0.38"\n[compatibility]\nexamples = "cases.json"\n' > b.toml
expect_fail E_API_CONTRACT unchecked-examples.hive "${command[@]}" -o unchecked-examples.hive
rm b.toml
# e_machine in the little-endian ELF header must match the launcher target.
cp scalar.so foreign.so
printf '%b' "$foreign_machine" | dd of=foreign.so bs=1 seek=18 conv=notrunc status=none
sed 's/"scalar.so"/"foreign.so"/' scalar.json > foreign.json
expect_fail "expected a Linux $arch shared library" foreign.hive \
  "$compiler" build-native-hive app.bee --provider scalar=foreign.json -o foreign.hive
printf 'print scalar.given("1000")\n' > app.bee
expect_fail E_TYPE wrong.hive "${command[@]}" -o wrong.hive
sed 's/"symbol":"given"/"symbol":"no_such_symbol"/' scalar.json > absent.json
expect_fail 'does not export' missing.hive "$compiler" build-native-hive app.bee --provider packing=absent.json -o missing.hive

printf 'extern int leaf(void); int supplier(void) { return leaf(); }\n' > side.c
printf 'extern int supplier(void); int wrap(int x) { return supplier() + x; }\n' > wrap.c
printf 'int leaf(void) { return 7; }\n' > leaf.c
cc -fPIC -shared leaf.c -Wl,-soname,libbee_leaf.so -o libbee_leaf.so
cc -fPIC -shared side.c -L. -lbee_leaf -Wl,-soname,libbee_side.so -o libbee_side.so
cc -fPIC -shared wrap.c -L. -lbee_side -o libbee_wrap.so
cat > wrapper-missing.json <<'JSON'
{"library":"libbee_wrap.so","license":"license-fixture.txt","dependencies":[{"library":"libbee_side.so","license":"license-fixture.txt"}],"functions":[{"name":"wrap","symbol":"wrap","type":"i32","arity":1}]}
JSON
expect_fail 'declare private dependency libbee_leaf.so' deps.hive "$compiler" build-native-hive app.bee --provider packing=wrapper-missing.json -o deps.hive

cat > wrapper.json <<'JSON'
{"library":"libbee_wrap.so","license":"license-fixture.txt","dependencies":[{"library":"libbee_side.so","license":"license-fixture.txt"},{"library":"libbee_leaf.so","license":"license-fixture.txt"}],"functions":[{"name":"wrap","symbol":"wrap","type":"i32","arity":1}]}
JSON
mkdir other
cp wrapper.json libbee_wrap.so libbee_side.so license-fixture.txt other/
printf 'int leaf(void) { return 20; }\n' > other/leaf.c
cc -fPIC -shared other/leaf.c -Wl,-soname,libbee_leaf.so -o other/libbee_leaf.so

mkdir backward
printf 'extern int callback(void); int supplier(void) { return callback(); }\n' > backward/side.c
printf 'extern int supplier(void); int callback(void) { return 7; } int wrap(int x) { return supplier() + x; }\n' > backward/wrap.c
cc -fPIC -shared backward/side.c -Wl,-soname,libbee_side.so -o backward/libbee_side.so
cc -fPIC -shared backward/wrap.c -Lbackward -lbee_side -o backward/libbee_wrap.so
cp wrapper-missing.json backward/provider.json
cp license-fixture.txt backward/
expect_fail 'references callback from a later-loaded library' backref.hive "$compiler" build-native-hive app.bee --provider packing=backward/provider.json -o backref.hive

printf 'print scalar.given(2147483648)\n' > app.bee
"${command[@]}" -o ../clean/range.hive
printf 'print scalar.given(1000)\nprint maths.cos(0.0)\nprint maths.hypot(3.0, 4.0)\nprint if compression.flags() > 0 then 1 else 0\nprint wrap_a.wrap(10)\nprint wrap_b.wrap(10)\n' > app.bee
"${command[@]}" --provider wrap_a=wrapper.json --provider wrap_b=other/wrapper.json -o ../clean/demo.hive
"${command[@]}" --provider wrap_a=wrapper.json --provider wrap_b=other/wrapper.json --self-contained -o ../clean/demo
"${command[@]}" --provider wrap_a=wrapper.json --provider wrap_b=other/wrapper.json --storage compact -o ../clean/compact.hive
"${command[@]}" --provider wrap_a=wrapper.json --provider wrap_b=other/wrapper.json --storage compact --self-contained -o ../clean/compact
"${command[@]}" --provider wrap_a=wrapper.json --provider wrap_b=other/wrapper.json --storage fast-start -o ../clean/explicit-fast.hive
cmp ../clean/demo.hive ../clean/explicit-fast.hive
expect_fail E_USAGE invalid-storage.hive "${command[@]}" --storage unknown -o invalid-storage.hive

cd ../clean
if [[ -n ${3:-} ]]; then
  cp demo.hive "$3"
fi
if [[ -n ${4:-} ]]; then
  cp demo "$4"
fi
rm -rf ../source
"$launcher" verify --allow-requirement "A compatible linux/$arch system ABI" demo.hive
# The executable also has a standard inspectable ZIP inventory and no second engine.
cp demo single.hive
inventory=$("$launcher" inspect single.hive)
grep -F '"path": "app.comb"' <<< "$inventory"
if grep -F '"path": "app"' <<< "$inventory"; then
  echo 'single-file Hive contains a duplicate engine' >&2
  exit 1
fi
for i in 1 2; do
  result=$(env -i PATH="$scratch/no-tools" BPACK_CACHE="$scratch/cache-$i" "$launcher" demo.hive)
  test "$result" = "$(printf '1000\n1.0\n5.0\n1\n17\n30')"
  single=$(env -i PATH="$scratch/no-tools" BPACK_CACHE="$scratch/single-cache-$i" ./demo)
  test "$single" = "$result"
  if find "$scratch/single-cache-$i/targets" -type f -name app.comb -print | grep -q .; then
    echo 'single-file Hive needlessly copied Comb into the cache' >&2
    exit 1
  fi
done
"$launcher" verify --allow-requirement "A compatible linux/$arch system ABI" compact.hive
cmp <("$launcher" inspect demo.hive) <("$launcher" inspect compact.hive)
test "$(stat -c %s compact.hive)" -lt "$(stat -c %s demo.hive)"
test "$(stat -c %s compact)" -lt "$(stat -c %s demo)"
printf 'Hive stored/compact: %s/%s bytes; single executable stored/compact: %s/%s bytes\n' \
  "$(stat -c %s demo.hive)" "$(stat -c %s compact.hive)" "$(stat -c %s demo)" "$(stat -c %s compact)"
test "$(env -i PATH="$scratch/no-tools" BPACK_CACHE="$scratch/compact-hive" "$launcher" compact.hive)" = "$result"
test "$(env -i PATH="$scratch/no-tools" BPACK_CACHE="$scratch/compact-single" ./compact)" = "$result"
if env -i PATH="$scratch/no-tools" BPACK_CACHE="$scratch/cache-range" "$launcher" range.hive >stdout.log 2>stderr.log; then
  echo 'i32 overflow was accepted' >&2
  exit 1
fi
grep -F 'argument does not fit i32' stderr.log
test ! -s stdout.log
