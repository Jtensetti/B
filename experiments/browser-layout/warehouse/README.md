# Warehouse round trip on Linux

This independent comparison uses a previously measured Bee input. It is
a repeatable control outside the browser, not a held-out workload.

## Registered before measuring the reference implementations

Use the exact valid 5,000-bin warehouse document from DICTIONARIES.md.
Require SHA-256 `61205f6e1f112cd9c44afd38905b6ef0db0340e4ab2406371c50a425c3c058e6`.
Each fresh process reads one complete JSON object, materialises it and
writes compact JSON followed by one newline. All references use their
standard JSON libraries. Compare parsed content including integer types,
all keys and list order against the original. Object order and escaping
may differ. Save each output length and digest. No streaming pass-through,
caching or per-input code. This valid-input test does not rate validation
of malformed data or enforce equal schema checks on dynamic languages.

Compare the exact Bee edition 0.38 warehouse binary from 628d879f on Linux
x86-64 against typed Go 1.25.14, CPython 3.12.16 and Node 24.24.0 JavaScript.
Require the same host, CPU affinity and files. Include process startup,
reading and writing. Exclude compilation and validation. Run one untimed
warmup block and 32 measured paired blocks, shuffling with seed 20261215
then rotating each group of four so positions are balanced. Use peak.c for
child RSS. Record every sample, including failures and warmup timings
outside the score. A missing, timed out, failed or mismatched process
invalidates a win. No discarded outliers. Require 10% lower median wall
time, nearest-rank p95 and median peak RSS against each comparator
separately. Also report paired wins. A single shared machine is insufficient
for a general language claim. Rust, C/C++, Swift, C# and separately
compiled TypeScript remain open.

Run from the Bee repository root with Go, a C compiler and the interpreters
on PATH. Use a fresh output file.

```sh
python3 experiments/browser-layout/warehouse/compare.py results.json
```

## 15 December 2026 · Linux x86-64

[Registration and runner](https://github.com/Jtensetti/B/commit/ad56af460c6ca2227ded4a70e9e24eb0065b2ef6) · [Raw samples](linux-628d879f.json) · [Bee revision](https://github.com/Jtensetti/B/commit/628d879f5d884a0b9cd986594250a4cd321f06bc)

All 132 processes, including four warmups, produced 248,738 bytes with
the expected contents. The Bee executable matched the earlier registered
binary byte for byte. Go sorts map keys, so equality was checked on parsed
objects. Each arm's output digest was stable. Times include loading the
runtime and libraries and a common process wrapper.

| Program | Median ms | p95 ms | Median peak KiB | Blocks with lower time for Bee |
| --- | ---: | ---: | ---: | ---: |
| Bee 628d879f | 21.65 | 76.74 | 15,096 | — |
| Go 1.25.14 | 23.07 | 39.68 | 9,548 | 20/32 |
| CPython 3.12.16 | 35.51 | 61.75 | 11,504 | 26/32 |
| Node 24.24.0 | 81.84 | 168.99 | 41,046 | 31/32 |

Bee cleared all three margins against Node, only the median against
CPython and none against Go. The 6.1% median difference against Go missed
the 10% target. Bee took 93.4% longer at p95 and used 58.1% more peak
memory at the median than Go. The result is a loss against the best
reference in every registered category.

This shared AMD EPYC 9V74 host exposed CPUs 0–8. The 31st of 32 measurements
sets p95, and the three slowest Bee samples were 59.83, 76.74 and 86.07 ms.
The experiment cannot separate scheduling noise from allocation or GC
costs. Keep these outliers. Next, profile allocations for typed dictionaries,
then repeat on dedicated hardware with the same input and fresh held-out
batches before drawing conclusions about other deployments.

[Follow-up on small dictionaries](INLINE.md) measures the subsequent experimental reader in separate pairs.
