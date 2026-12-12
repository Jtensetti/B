# Combined Preview verification

The integration starts at e65b850 (main 97d51d2 and the heads of #351–365).
Use the unchanged [native series](README.md) once per measured revision on
Linux amd64, CPU 8. Retain all pairs, failures, build times, first answers,
kernel times and RSS. Run the existing [package study](../../bpack/README.md)
with both compact and fast-start profiles in fresh directories. Use the
existing invoice comparison with its default 25,000 rows and seven pairs,
then the unmodified [ledger workflow](../../ledger-workflow/README.md) for phase timings
and command counts. These are engineering replays. Independent registration,
custody and scoring remain separate.

For the signed column implementation, run the following diagnostic before
and after changing the implementation. Keep all nine inputs and all three
observations. Its times have no weight in the native series.

```sh
cd b_lang/nativevm
taskset -c 6 go test -tags bee_native_cabi -run '^$' -bench '^BenchmarkPackedSelection$' -benchtime 200ms -count 3 -cpu 1
```

## Full local replay

Use the Linux tools in [verify_release_linux.sh](../../../scripts/verify_release_linux.sh),
NumPy 2.3.5, Bun, Chromium, Python Playwright, an optional qemu-aarch64 and a full checkout. Fetch the locked Cargo dependencies in
`experiments/bee-rust-replacement/baseline` before going offline. Install
the locked npm dependencies in both `experiments/node-interop` and
`experiments/sibling/environment`. Run with an available logical CPU
and a fresh output directory outside the repository.

```sh
bash scripts/replay_preview_linux.sh 8 /tmp/bee-replay
(cd /tmp/bee-replay && sha256sum -c SHA256SUMS)
```

The runner records each driver's exit code in `status.tsv` and keeps going
after individual failures. The browser check binds all accepted web literals to their original output or required error and fails for missing or unknown cases. Check both JavaScript reports. A restricted
export refusal still appears as a difference. Supply the published hashes
to the [independent scorer](../../blind-library-upgrades/README.md) only
after custody, publication and label disclosure.
