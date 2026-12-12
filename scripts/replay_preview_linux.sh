#!/usr/bin/env bash
# Engineering replays only. Never starts the blind or maintenance studies.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# != 2 || ! $1 =~ ^[0-9]+$ || $(uname -sm) != "Linux x86_64" ]]; then
    echo "Usage on Linux amd64: bash scripts/replay_preview_linux.sh CPU NEW_RESULT_DIR" >&2
    exit 2
fi
git diff --quiet HEAD -- && [[ -z $(git ls-files --others --exclude-standard) ]] || {
    echo 'Start in a clean checkout' >&2
    exit 2
}
for command in go cc python node bun rustc cargo javac jlink unshare; do command -v "$command" >/dev/null; done
python -c 'import numpy, PyInstaller, jpype, ziglang, pytest, os, sys; assert int(sys.argv[1]) in os.sched_getaffinity(0)' "$1"
test -d experiments/node-interop/node_modules/semver
test -d experiments/sibling/environment/node_modules/semver
mkdir -- "$2"
out=$(cd "$2" && pwd)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export GITHUB_SHA=$(git rev-parse HEAD)
export PATH="$scratch:$PATH" BVM="$scratch/bvm"
printf '%s\n' "$GITHUB_SHA" > "$out/revision"
(cd b_lang/nativevm && CGO_ENABLED=0 go build -mod=vendor -trimpath -buildvcs=false -o "$BVM" .)
CGO_ENABLED=0 go build -trimpath -o "$scratch/control" experiments/permanence/offline-2/control.go
emulation=()
if command -v qemu-aarch64 >/dev/null; then
    (cd b_lang/nativevm && GOARCH=arm64 CGO_ENABLED=0 go build -mod=vendor -trimpath -buildvcs=false -o "$scratch/arm" .)
    emulation=(--emulator "$(command -v qemu-aarch64)" --emulated-engine "$scratch/arm")
fi
sha256sum "$BVM" > "$out/engine.sha256"
failed=0
record() {
    local name=$1 rc=0
    shift
    "$@" > "$out/$name.log" 2>&1 || rc=$?
    printf '%s\t%d\n' "$name" "$rc" | tee -a "$out/status.tsv"
    if (( rc )); then failed=1; fi
}
# The registered drivers own pairing, workload selection and thresholds.
# A failure in one series must not hide the rest of the observations.
record native python experiments/bee-rust-replacement/native/compare_native.py --cpu "$1" --output "$out/native.json"
for mode in fast-start compact; do
    record "$mode" python experiments/bpack/measure.py --storage "$mode" --engine "$BVM" \
        --out "$out/$mode.json" --workspace "$scratch/$mode" "${emulation[@]}"
done
invoice() {
    local study=experiments/bee-rust-replacement
    "$BVM" build "$study/rollup.bee" --edition 0.38 --target native -o "$scratch/rollup" || return 1
    "$BVM" build "$study/rollup-summary.bee" --edition 0.38 --target native -o "$scratch/summary" || return 1
    cargo build --manifest-path "$study/baseline/Cargo.toml" --release --locked --offline \
        --target-dir "$scratch/cargo" || return 1
    python "$study/compare.py" "$scratch/rollup" "$scratch/cargo/release/invoice-rollup-reference" \
        --bee-summary "$scratch/summary" > "$out/invoice.json"
}
record invoice invoice
record ledger python experiments/ledger-workflow/compare.py --out "$out/ledger.json"
record rollback python -I tests/check_hive_offline.py --platform linux-amd64 --engine "$BVM" \
    --control "$scratch/control" --out "$out/rollback.json"
record release bash scripts/verify_release_linux.sh
record sources python -m scripts.replay_native_source_cases
record export-history python -m scripts.replay_native_history --export "$scratch/history.json"
record history python -I scripts/replay_native_history.py --replay "$scratch/history.json" --engine "$BVM" --summary "$out/history.json"
record exact python -m scripts.replay_preview_exports --target js-exact --artifacts isolated
record js python -m scripts.replay_preview_exports --target js
record upgrades python experiments/library-upgrades/replay.py --out "$out/upgrades.json"
record receipt-checks python -m pytest -q tests/test_blind_preflight.py tests/test_release_score.py experiments/blind-library-upgrades/test_analysis.py
git diff --quiet HEAD -- && [[ $(git rev-parse HEAD) == "$GITHUB_SHA" ]] || {
    echo "Checkout changed during verification" >&2
    exit 2
}
(cd "$out" && sha256sum ./* > SHA256SUMS)
exit "$failed"
