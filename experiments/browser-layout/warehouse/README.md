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
