# Combined Preview verification

The integration starts at e65b850 (main 97d51d2 and the heads of #351–365).
Use the unchanged [native series](README.md) once per measured revision on
Linux amd64, CPU 8. Retain all pairs, failures, build times, first answers,
kernel times and RSS. Run the existing [package study](../../bpack/README.md)
with both compact and fast-start profiles in fresh directories. Use the
unmodified [ledger workflow](../../ledger-workflow/README.md) for phase timings
and command counts. These are engineering replays. Independent registration,
custody and scoring remain separate.

For the signed column implementation, run the following diagnostic before
and after changing the implementation. Keep all nine inputs and all three
observations. Its times have no weight in the native series.

```sh
cd b_lang/nativevm
taskset -c 6 go test -tags bee_native_cabi -run '^$' -bench '^BenchmarkPackedSelection$' -benchtime 200ms -count 3 -cpu 1
```
