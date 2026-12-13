# Levenshtein results, 13 December 2026

[See the new measurement on main, commit `ee3119e0`](main-ee3119e0/README.md).

**Bee was fastest in all five blocks.** These are measurements of the pinned
programs on one Linux x86-64 VM. They are local results, independent of the
upstream project's published timings.

| Program | Process median (s) | Observed range (s) | Measured runs |
| --- | ---: | ---: | ---: |
| Bee 0.39-preview, native, SSE2 | 0.075755 | 0.074190–0.091551 | 5 |
| Rust release | 1.199659 | 1.147593–1.400698 | 5 |
| Go | 1.733821 | 1.526791–1.944936 | 5 |
| JavaScript, Node | 3.219078 | 3.171863–3.484937 | 5 |
| Python | 99.275836 | Single observation | 1 |

The Rust median was 15.84 times the Bee median. Even the slowest measured
Bee process took less than one twelfth of the fastest Rust process. The
previous Bee observation on 1d9174f was 1,395.249 s. That single historical
observation divided by the new median gives about 18,418. The old run was
separate, so the five-block comparison above is the stronger evidence.

## What was measured

* [Code revision](https://github.com/Jtensetti/B/tree/674625cac1b04a575ea013748c00536dd5f13b50)
  and [external input revision](https://github.com/christianscott/levenshtein-distance-benchmarks/tree/8d94524792ac2f5fd6cc6eed0a78160c7e2de815).
  The Bee sources are unchanged from the original experiment. The serialized
  benchmark Comb from the old and new seed compilers was byte-identical,
  SHA-256 `4687e9c0205d3ca197310d0fb3fa493c0b0c1bb78915c311f81cd57c8e03f6a1`.
* Intel Xeon Platinum 8573C, Linux x86-64, logical CPU 0, GOMAXPROCS=1. Each
  process includes startup and input handling. The four fastest programs each
  had one unscored warm-up followed by five shuffled blocks. Python
  was timed separately. The [full procedure](../README.md) includes all
  toolchains and explains the checksum instrumentation and exclusion of C.
* Each program matched the 1,111 adjacent reference values. All timed processes
  returned 29,520,000. The separate [trace audit](audit.jsonl) checked all
  11,120,000 active results on each of two builds. The 950,000 recorded
  batches cover 576,000,000 logical cells, derived from the verified grid
  sizes. Partially filled vectors also execute unused padding lanes.
* The speedup comes from proving a particular family of pure row recurrences,
  reusing immutable packed input, computing on unboxed integers, and running
  independent pairs in parallel within one CPU core. The published reference
  programs retain their original scalar kernels. A hand-vectorized Rust
  implementation could behave differently. No conclusion about general
  language speed, longer texts or Unicode follows from these short ASCII words.

## Evidence and sensitivity checks

* [Protocol and hashes](comparison/protocol.json), [all process observations](comparison/runs.jsonl),
  [summary](comparison/summary.json), [single Python observation](python/runs.jsonl)
  and [Python protocol](python/protocol.json).
* [Extra runs](extra.json) include one invocation per upstream shell entry
  plus the Bee drop-in. The respective reported times were 0.104174 s for
  Bee, 1.057032 s for Rust and 1.493091 s for Go. All three printed the full
  expected vector on stderr. The timers differ, so these numbers stay separate.
* On the same host, adding `-tags=purego` to the Bee build disabled the
  assembly path. One warm-up and five new processes using the same sample,
  checksum and affinity gave a median of 0.517856 s. This measures the portable
  path on amd64. Other architectures were not timed.
* [Differential tests](differential.txt) cover separate inputs and scoring rules.
  [Allocation observations](allocations.txt) use the existing
  `BenchmarkRuntimeProgram` with the old 100-pass Comb and sample. The median
  was 74,354 allocations and 1,882,192 allocated bytes. The earlier profile
  recorded 46,767,496 allocations and 1,680,823,688 bytes. These figures
  measure cumulative allocations, separate from process time and peak RAM.

To repeat the allocation check after following the build and preparation
instructions in the parent directory, run from the repository root.

```sh
exp="$PWD/experiments/levenshtein"
sed 's/let repetitions = 10000/let repetitions = 100/' "$exp/bench-10000.bee" > "$exp/build/bench-100.bee"
"$exp/build/bvm" build "$exp/build/bench-100.bee" --edition 0.39-preview --target comb -o "$exp/build/bench-100.comb"
(cd b_lang/nativevm && BEE_BENCH_COMB="$exp/build/bench-100.comb" BEE_BENCH_INPUT="$exp/build/refs/sample.txt" \
  GOMAXPROCS=1 CGO_ENABLED=0 taskset -c 0 go test -mod=vendor -p=1 -count=3 -run '^$' -bench '^BenchmarkRuntimeProgram$' -benchtime=1x .)
```
