# Invoice rollup on macOS arm64

On the frozen million-row invoice input, the standard Bee summary finished in a median of **131.047 ms**. The fastest non-Bee implementation tested here was Go decoding the entire file at **516.719 ms**. The smallest Bee executable was **3,798,185 bytes**. Every other language tested shipped a smaller file.

This is a local supplement to the [stream-ledger registration](../stream-ledger/PLAN.md). The machine had no Rust compiler or Cargo, so the registered Rust comparator and Linux performance gates remain unmeasured here. The C, Go and Swift solutions were written for this comparison. The observations cover specific implementations and JSON libraries on one shared machine. They do not establish a general language ranking.

## All results

Each time is the median of seven fresh process runs, including startup, file input through stdin, parsing, validation, aggregation, output and exit. Each memory value is the median of seven process peak resident set sizes in MiB. The [full sample file](competition/results-darwin-arm64.json) includes execution order, all 98 observations, source hashes and binary hashes.

| Executable | File bytes | 25,000 rows, ms | Peak MiB | 1,000,000 rows, ms | Peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bee, summary | 5,688,729 | 7.777 | 6.89 | 131.047 | 6.95 |
| Bee, summary with pure runner | 3,798,185 | 7.205 | 6.28 | 138.390 | 6.39 |
| Bee, lists | 5,688,248 | 10.715 | 12.72 | 363.658 | 213.55 |
| Go, whole file | 2,511,618 | 13.806 | 10.22 | 516.719 | 187.75 |
| Go, streaming decoder | 2,511,618 | 16.411 | 5.47 | 702.555 | 10.69 |
| C, statically linked json-c | 71,576 | 21.146 | 25.30 | 1,485.557 | 667.92 |
| Swift, Foundation | 60,640 | 36.963 | 16.23 | 1,742.482 | 366.34 |

## Where Bee loses

- **Executable size.** Even the pure runner is 1.51 times the Go file, 53.1 times the C file and 62.6 times the Swift file. OS libraries are excluded from every file size. Swift relies on system Foundation and Swift runtime libraries. C includes the static json-c archive. The Bee files include a Go-based execution engine and the program.
- **Memory with ordinary lists.** On one million rows the list version used 213.55 MiB, more than Go's whole-file decoder at 187.75 MiB. The Bee summary can fuse validation and aggregation without retaining every row. The two Bee forms produce the same checked results, yet choosing the list form cost about 31 times the peak memory of the standard summary.
- **Small inputs.** Go's streaming decoder used the least memory at 25,000 rows. The difference between the two Bee summary runners varied with input size and run order. On one million rows, standard summary times ranged from 109.853 to 161.049 ms and pure runner times ranged from 111.421 to 150.392 ms.

## What was checked

The [supplement driver](competition/run.py) verifies the seven frozen SHA-256 values in the [original manifest](../stream-ledger/frozen.sha256). It reuses the original [input generator, oracle, validation cases and shuffled timing loop](../bee-rust-replacement/compare.py) and [C process meter](../bee-rust-replacement/meter.c). Each size passed the original three accepted and eight rejected cases for every binary before timing. Each timed result also matched the independent report oracle. Rejection requires exit 1, a diagnostic and empty stdout. Success compares parsed JSON values, allowing whitespace and field-order differences.

Before either timed series, every executable also passed an escaped, reordered 9,009-row case with an odd total above 2⁵³ and six rejection checks covering wrong container types, nulls, missing status and Boolean amounts. Coverage is limited to these checked cases. Duplicate keys, every numeric spelling, invalid Unicode and non-seekable streams were outside this comparison.

The target was macOS 27.0.1 arm64 with Go 1.27.4, Apple clang 21.0.0, json-c 0.19, Swift 6.4.2 and Python 3.14.6. The driver reports Darwin's raw wait4 RSS values in bytes and recomputes medians from the samples. CPU affinity, other system load and filesystem caching were uncontrolled. Build time, energy, model cost and independent implementation effort remain unmeasured.

## Reproduce

Use Python 3.12 or newer on macOS with the Go toolchain, Apple command-line tools and a json-c installation containing its static archive. Choose a new output file. Run from the repository root.

```sh
python3 -I experiments/toolchain/competition/run.py \
    --revision 6af84a0a798d83187477923256e800f1bcb813e1 \
    --json-c /opt/homebrew/opt/json-c \
    --out /tmp/bee-invoice-darwin.json
```

The driver builds a fresh VM and pure runner from the specified Git revision using vendored dependencies, CGO disabled and stripped binaries. The original [list](../bee-rust-replacement/rollup.bee) and [summary](../bee-rust-replacement/rollup-summary.bee) programs use edition 0.38. The [Go implementations](competition/invoice.go) select bulk or streaming JSON decoding at link time. [C](competition/invoice.c) and [Swift](competition/invoice.swift) compile with optimizations enabled. The original driver relocates each binary to a fresh directory and clears PATH for execution. Existing historical results are left untouched.
