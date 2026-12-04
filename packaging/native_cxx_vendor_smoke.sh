#!/usr/bin/env bash
# Pin GNU C++ library code and its private runtime dependency closure.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
output=$(realpath -m "${2:?executable output}")
source_license=$(realpath "${3:?fixture license}")
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"
mkdir vendor

cat > provider.cpp <<'EOF'
#include <cstdint>
#include <regex>
#include <string>
#include <unistd.h>
extern "C" int32_t bee_match(int32_t n) {
    return std::regex_match(std::to_string(n), std::regex{"[1-9][0-9]{2}"}) ? 1 : 0;
}
extern "C" unsigned long bee_cxx_pid() { return static_cast<unsigned long>(getpid()); }
EOF
g++ -std=c++17 -O2 -fno-exceptions -Wl,--as-needed -shared -fPIC provider.cpp -o cxx.so
if readelf -d cxx.so | grep -F 'Shared library: [libgcc_s.so.1]'; then
  echo 'fixture must obtain libgcc transitively through libstdc++' >&2
  exit 1
fi
cp -L "$(g++ -print-file-name=libstdc++.so.6)" vendor/
cp -L "$(g++ -print-file-name=libgcc_s.so.1)" vendor/
cp /usr/share/doc/libstdc++6/copyright vendor/libstdcxx-license.txt
cp /usr/share/doc/libgcc-s1/copyright vendor/libgcc-license.txt
cp "$source_license" fixture-license.txt
cat > provider.json <<'EOF'
{"library":"cxx.so","license":"fixture-license.txt","dependency_dir":"vendor","dependency_licenses":{"libstdc++.so.6":"libstdcxx-license.txt","libgcc_s.so.1":"libgcc-license.txt"},"functions":[{"name":"match","symbol":"bee_match","type":"i32","arity":1},{"name":"process_id","symbol":"bee_cxx_pid","type":"u64","arity":0}]}
EOF
printf 'print cxx.match(999)\nprint cxx.match(42)\nprint cxx.process_id()\n' > app.bee

command=("$compiler" build-native-hive app.bee --provider cxx=provider.json --self-contained)
mv vendor/libgcc_s.so.1 hidden.so
if "${command[@]}" -o bad >stdout.log 2>stderr.log; then
  echo 'native builder borrowed a C++ library from the host' >&2
  exit 1
fi
grep -F 'expected a regular file in dependency_dir: libgcc_s.so.1' stderr.log
test ! -e bad
mv hidden.so vendor/libgcc_s.so.1
sed 's|"libgcc_s.so.1":"libgcc-license.txt"|"unused.so":"libgcc-license.txt"|' provider.json > unlicensed.json
if "$compiler" build-native-hive app.bee --provider cxx=unlicensed.json --self-contained -o bad >stdout.log 2>stderr.log; then
  echo 'native builder accepted an unlicensed private library' >&2
  exit 1
fi
grep -F 'declare a local license for private dependency libgcc_s.so.1' stderr.log
test ! -e bad
"${command[@]}" -o "$output"
