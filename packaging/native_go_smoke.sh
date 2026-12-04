#!/usr/bin/env bash
# A trusted Go C-export runs in the Bee process, not in a separate worker.
set -euo pipefail

compiler=$(realpath "${1:?native ABI compiler}")
output=$(realpath -m "${2:?executable output}")
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"

cat > provider.go <<'EOF'
package main

/* #include <stdint.h> */
import "C"

import (
    "math"
    "os"
)

//export bee_go_hypot
func bee_go_hypot(a, b C.double) C.double { return C.double(math.Hypot(float64(a), float64(b))) }

//export bee_go_pid
func bee_go_pid() C.ulong { return C.ulong(os.Getpid()) }

func main() {}
EOF
CGO_ENABLED=1 go build -buildvcs=false -buildmode=c-shared -trimpath -o libbee_go.so provider.go
goroot=$(go env GOROOT)
cat "$goroot/LICENSE" "$goroot/PATENTS" > go-license.txt
cat > provider.json <<'EOF'
{"library":"libbee_go.so","license":"go-license.txt","functions":[{"name":"hypot","symbol":"bee_go_hypot","type":"f64","arity":2},{"name":"process_id","symbol":"bee_go_pid","type":"u64","arity":0}]}
EOF
printf 'print carrier.hypot(3.0, 4.0)\nprint carrier.process_id()\n' > app.bee
"$compiler" build-native-hive app.bee --provider carrier=provider.json --self-contained -o "$output"
