<img align="right" src="design/pollen/comb.svg" width="64" height="64" alt="">

# Bee

[![Language checks](https://github.com/Jtensetti/B/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jtensetti/B/actions/workflows/ci.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-ffca42?labelColor=21182f)](LICENSE)

Bee is a statically typed language that lets you specify what changes and what stays the same.

[Guide](docs/language-tour.md) · [Examples](examples) · [Reference](docs/language.md) · [Standalone compiler](experiments/toolchain/README.md)

## Try Bee

Children ride free on Saturdays in the [booking example](examples/also/booking.bee). This [Sunday rule](examples/also/sunday.bee) extends the offer while protecting two other functions.

```bee
also free_entry(true, "sun") keeping seats, recipient
```

Run both versions from the repository root with Python 3.11+ in a virtual environment.

```sh
python -m pip install .
b run examples/also/booking.bee
b run examples/also/booking.bee --with examples/also/sunday.bee
```

The fare drops from **100 to 0**. Both runs leave seven seats and send the receipt to the buyer.

## Levenshtein performance

Bee 0.39-preview won **10 of 10 rounds** when we ran [Christian Scott’s benchmark](https://github.com/christianscott/levenshtein-distance-benchmarks/tree/8d94524792ac2f5fd6cc6eed0a78160c7e2de815).
On one logical CPU, Bee computed **11.12 million distances in 77.79 ms** (five-run median with the original reference binaries).

[![Five-run medians with the original reference binaries. Bee 77.79 ms, Rust 1,203.69 ms, Go 1,632.51 ms, Node.js 3,304.12 ms.](experiments/levenshtein/results/main-ee3119e0/timings.svg)](experiments/levenshtein/results/main-ee3119e0/README.md)

Bee used SSE2 to compare up to 16 short ASCII word pairs at once. The scalar Rust reference took **15.5× as long** in the series shown.

[Source](experiments/levenshtein/bench-10000.bee) · [Both series and raw timings](experiments/levenshtein/results/main-ee3119e0/README.md) · [Reproduce](experiments/levenshtein/README.md#reproduce)

## Execution and libraries

The [Preview compiler](bootstrap/README.md) is written in Bee and runs on a Go VM.
[Hive](experiments/toolchain/README.md#preserve-a-project-before-it-changes) preserves a project with its compiler.

The hosted `b` command [calls supported functions](docs/interop.md) from Python, Node.js, Go, Rust and .NET.
[Library examples](docs/library-examples.md) check their behavior after upgrades.
