# Small text dictionaries, series 3

Register on Linux amd64 after the cross-language comparison and before
editing the typed reader. On the existing 5,000-bin fixture, 100 iterations
of BenchmarkRuntimeProgram at 628d879f allocated 11,238,593 bytes and
95,514 objects per iteration. A sampled alloc_space profile charged 44.72%
to object.set and 11.81% to newObject. Test whether the VM's existing
four inline cells can avoid hash maps in small typed dictionaries. Preserve
key order, fallback, diagnostics, mutation, copies and promotion on growth.

Compare the VM at 628d879f against one candidate. Use Go 1.25.14 with
CGO_ENABLED=0, vendored code, trimpath and buildvcs=false for executables.
Use edition 0.38, the warehouse input and program next to this comparison,
and a separate application control from Queen's Hive 7a34574. Generate
the latter using 150 consecutive copies of test_responsive_media.CARD,
Document('https://example.test/').finish(width=1024), and json.dumps defaults.
Require these input digests in order.

* 61205f6e1f112cd9c44afd38905b6ef0db0340e4ab2406371c50a425c3c058e6
* 918e9713e06b47890597c4dc569d9fc44d46dfc884e133f1c71c92a4a6764414

Use the same fresh-process trial and peak RSS wrapper as series 2, one
warmup pair then 32 pairs with alternating order per input. Start with
628d879f. Require identical bytes and successful exits including warmups,
128 valid and 16 rejected document checks, full Go tests and race checks.
Require at least 25% fewer allocated bytes and objects on the warehouse
input (100 iterations using the same BIR with BenchmarkRuntimeProgram),
at least 10% lower median latency and peak RSS, and no p95 loss.
On the application control allow no more than 5% regression for each of
the three process metrics. Save failures, no reruns or pooling. This
is a separate experimental candidate. Do not advance the browser pin
based on these two workloads alone.

## Results · 15 December 2026

[Registration](https://github.com/Jtensetti/B/commit/fd393f6cef295e9f6bc9043a78d2cb8f8fce45d1) · [Reader and tests](https://github.com/Jtensetti/B/commit/c8e67d3c63572b6c20d3d0401f03b66fcad2497b) · [QH control](https://github.com/Jtensetti/queens-hive/commit/7a34574ae4cfe31235f698ad9c0f631154ef9d49) · [All observations](linux-c8e67d3c.json)

The reader now uses inline storage for the first four text keys in a typed
dictionary. The fifth distinct key promotes it to the existing map.
Duplicates still send the whole document to the canonical reader.

| Control | Median ms, pin → candidate | p95 ms | Median peak KiB | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| Warehouse | 26.00 → 19.68 | 49.58 → 46.48 | 15,096 → 11,256 | 24/32 |
| QH 150 image cards | 34.24 → 30.48 | 47.44 → 39.91 | 9,592 → 9,720 | 23/32 |

On the warehouse program, allocations fell from 95,514 to 50,754 per
iteration and cumulative allocated bytes fell from 11,238,685 to 7,073,150.
These counters exclude process setup. The first empty-dictionary
representation check failed before the patch. The growth test now covers
zero through eight keys, copy isolation, order, extensions and escaped
duplicates. Go tests, race tests, vet and 53,384 fuzz executions passed.
All 132 processes produced identical bytes within each program. The
verification script matched 128 valid and 16 rejected documents, including
diagnostics and exit codes.

All registered local thresholds passed. Peak memory for the QH control
still rose by 128 KiB (1.33%). The shared machine was also running a fuzz
job during part of the measurement window. The alternating order helps
balance this load but cannot eliminate noise. Do not compare these times
directly with the earlier language comparison. A new randomized cross-language
run, independent workloads, other architectures and integration in the
Mac app remain open.

To reproduce, use the same toolchain as the previous series, CPython
3.12.16 and full histories of both repositories. From the Bee root run

```sh
python3 experiments/browser-layout/warehouse/inline.py ../queens-hive inline-local.json
```

All 753 local Linux tests passed in a separate QH worktree with the
experimental compiler. Its compiler and both application executables
matched the hashes recorded here. The browser remains pinned to 628d879f.

## Registered cross-language follow-up

For the distinct c8e67d3c executable, repeat the [original](README.md)
cross-language control unchanged in one new series. Use the same seed,
machine, runtimes, order, 32 measured paired blocks, one warmup, input,
validity checks, 10% thresholds, and retain every outlier. Check its
binary hash against the paired measurement above. Report each metric
against the new contemporaneous references. No pooling with the first
series. Use compare.py --inline with a fresh output path.

### Cross-language results

[Locked plan and code](https://github.com/Jtensetti/B/commit/de54edf790087c156b66579fa47c5e2cf6cea0ab) · [Raw samples](references-c8e67d3c.json)

The fresh comparison used the same reference executables, input and
CPU affinity as the first one. Each of 132 processes returned the correct
248,738-byte result. All margins below are within this series alone.

| Program | Median ms | p95 ms | Median peak KiB | Pairs with faster Bee |
| --- | ---: | ---: | ---: | ---: |
| Bee c8e67d3c | 14.53 | 24.19 | 11,128 | — |
| Go 1.25.14 | 22.80 | 30.77 | 9,548 | 31/32 |
| CPython 3.12.16 | 35.28 | 49.92 | 11,504 | 32/32 |
| Node 24.24.0 | 85.02 | 136.92 | 41,132 | 32/32 |

Bee met both time thresholds against all three programs. It needed 1,580
KiB more peak memory at the median than Go. Its 376 KiB advantage against
CPython fell short of 10%. Only Node was behind by the required margin
on all three measures. Measured reference p95 values also varied between
series, so the first-to-last time difference cannot be attributed solely
to the new storage layout. Dedicated machines, held-out data and the other
reference languages are still needed.
