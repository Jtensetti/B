#!/usr/bin/env bash
# Real upstream zlib, a typed seed and a borrowed length-delimited buffer.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"
mkdir source clean
cd source
case "$(uname -m)" in
  x86_64) multiarch=x86_64-linux-gnu ;;
  aarch64) multiarch=aarch64-linux-gnu ;;
  *) exit 1 ;;
esac
cp -L "/lib/$multiarch/libz.so.1" .
cp /usr/share/doc/zlib1g/copyright license.txt
cat > provider.json <<'JSON'
{"library":"libz.so.1","license":"license.txt","functions":[{"name":"checksum","symbol":"crc32_z","type":"u64_text","arity":2}]}
JSON
cat > app.bee <<'BEE'
print compression.checksum(0, "123456789")
print compression.checksum(33, "Bee 🍯")
print compression.checksum(33, "")
print compression.checksum(33, "Be\u0000e")
BEE
"$compiler" build-native-hive app.bee --provider compression=provider.json --self-contained -o ../clean/app
printf 'print compression.checksum(0, 7)\n' > wrong.bee
if "$compiler" build-native-hive wrong.bee --provider compression=provider.json --self-contained -o ../clean/wrong 2>bad.log; then
  echo 'native buffer unexpectedly accepted Int instead of Text' >&2
  exit 1
fi
grep -F 'E_TYPE' bad.log
test ! -e ../clean/wrong
printf 'print compression.checksum(-1, "7")\n' > wrong.bee
if "$compiler" build-native-hive wrong.bee --provider compression=provider.json --self-contained -o ../clean/range-static 2>bad.log; then
  echo 'native buffer unexpectedly sealed a constant negative unsigned seed' >&2
  exit 1
fi
grep -F 'argument 1 does not fit u64' bad.log
test ! -e ../clean/range-static
printf 'let seed: Int = read_json(read_input())\nprint compression.checksum(seed, "7")\n' > wrong.bee
"$compiler" build-native-hive wrong.bee --provider compression=provider.json --self-contained -o ../clean/range
cd ../clean
if [[ -n ${2:-} ]]; then
  cp app "$2"
fi
rm -rf ../source
test "$(env -i PATH= BPACK_CACHE="$scratch/empty" ./app)" = "$(printf '3421780262\n3277659019\n33\n2064849901')"
if printf -- '-1\n' | env -i PATH= BPACK_CACHE="$scratch/negative" ./range >out.log 2>range.log; then
  echo 'native buffer unexpectedly accepted a negative unsigned seed' >&2
  exit 1
fi
grep -F 'argument does not fit u64' range.log
test ! -s out.log
