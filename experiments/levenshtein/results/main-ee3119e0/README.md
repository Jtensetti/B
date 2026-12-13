# 11.12 million Levenshtein distances in 77.79 ms

**Bee finished first in all ten rounds** against the Rust, Go and Node.js
programs in [Christian Scott’s benchmark](https://github.com/christianscott/levenshtein-distance-benchmarks/tree/8d94524792ac2f5fd6cc6eed0a78160c7e2de815).
With the same reference binaries as before the merge, the Rust program
took **15.47× as long** as Bee by median wall time.

[Main `ee3119e0`](https://github.com/Jtensetti/B/commit/ee3119e0b385e37a783afab073250f4b778aa2f0) · [Bee 0.39-preview](../../bench-10000.bee) · 13 December 2026

![Median process times with the original binaries. Bee 77.79 ms, Rust 1,203.69 ms, Go 1,632.51 ms, Node.js 3,304.12 ms.](timings.svg)

## Two runs of the same experiment

We built Bee from the merge commit and ran two series of five rounds.
The first used freshly built references. The second reused the exact
reference binaries from the [earlier comparison](../README.md).
The Bee and Rust executables were byte-identical across the two series.
Only the Go executable differed. The fresh build used `CGO_ENABLED=0`
and the original used `CGO_ENABLED=1`.

| Program | Fresh builds · median | Original references · median |
| :--- | ---: | ---: |
| **Bee 0.39-preview** | **83.83 ms** | **77.79 ms** |
| Rust (release) | 1,199.90 ms | 1,203.69 ms |
| Go | 1,556.00 ms | 1,632.51 ms |
| JavaScript (Node.js) | 3,170.01 ms | 3,304.12 ms |

The Rust program took 14.31× as long in the first series and 15.47×
in the second. Even the slowest Bee run (137.21 ms)
finished ahead of the fastest Rust run (1,163.75 ms).

Each process ran 10,000 passes over short ASCII words on one logical CPU
of an Intel Xeon Platinum 8573C Linux x86-64 VM. We included startup,
input preparation and checksum output. Each series began with one
unscored warm-up per program. We then timed fresh processes in shuffled
order, one at a time. Compilation preceded timing.

## What changed in Bee

The [Bee program](../../bench-10000.bee) is unchanged. The engine now
[recognizes recursive row calculations](../../../../b_lang/nativevm/row_scan.go)
and groups independent word pairs by grid size. It reuses one row of
working memory and computes up to 16 distances in parallel with SSE2.
It reuses the packed input and recomputes every distance on every pass.

The reference implementations process one pair at a time. These times
compare specific programs on one machine. Different word lengths or a
vectorized Rust implementation could change the ranking.

## Verification

Each program matched all 1,111 adjacent reference distances. Every pass
also compares the first entry with the empty string. All timed processes
returned **29,520,000**. In a separate [trace audit](audit.jsonl), both the
default and portable Bee builds matched all 11,120,000 expected results.

| Series | Measurements | Build and run details |
| :--- | :--- | :--- |
| Fresh builds | [All runs](comparison/runs.jsonl) · [Summary](comparison/summary.json) | [Versions, order and hashes](comparison/protocol.json) |
| Original references | [All runs](repeat/runs.jsonl) · [Summary](repeat/summary.json) | [Versions, order and hashes](repeat/protocol.json) |
| Python, one separate run | [Observation](python/runs.jsonl) · [Summary](python/summary.json) | [Versions and hashes](python/protocol.json) |

[Reproduce the experiment](../../README.md#reproduce) from the
[measured commit](https://github.com/Jtensetti/B/tree/ee3119e0b385e37a783afab073250f4b778aa2f0).
Set `CGO_ENABLED=0` for the first preparation. For the second, reuse the
references from the earlier comparison or prepare them with `CGO_ENABLED=1`.
The [method](../../README.md#work-and-checks) describes the checksum patch
and why the upstream C program was excluded.

[Differential tests](differential.txt) · [Portable build and original shell scripts](extra.json)
