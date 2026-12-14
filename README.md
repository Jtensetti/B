# <img src="design/pollen/comb.svg" width="36" height="36" align="absmiddle" alt=""> Bee

Bee is a statically typed programming language for software whose rules change over time.
Its compiler checks both the change you request and the behavior you want to preserve.

[Language guide](docs/language-tour.md) · [Examples](examples) · [Standalone compiler](experiments/toolchain/README.md) · [Reference](docs/language.md)

## A Sunday ticket

Children travel free on Saturdays. The [booking program](examples/also/booking.bee)
uses this rule to calculate a ticket price.

```bee
fn free_entry(child: Bool, day: Text) -> Bool pure = child and day == "sat"
fn price(child: Bool, day: Text) -> Int pure = if free_entry(child, day) then 0 else 100
```

[One line](examples/also/sunday.bee) extends free entry to Sundays.

```bee
also free_entry(true, "sun") keeping seats, recipient
```

Bee rejects the change if either protected function depends on this rule, even indirectly.

## Install and run

In a checkout of this repository, install the hosted tools with Python 3.11 or later.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
b run examples/also/booking.bee
b run examples/also/booking.bee --with examples/also/sunday.bee
```

The price drops from **100 to 0**. Both runs leave seven seats and send the receipt to the buyer.

## Levenshtein performance

**Bee finished first in all ten rounds** when we ran
[Christian Scott’s benchmark](https://github.com/christianscott/levenshtein-distance-benchmarks/tree/8d94524792ac2f5fd6cc6eed0a78160c7e2de815).
With the original reference binaries, Bee 0.39-preview computed **11.12 million distances
in 77.79 ms** on one logical CPU (median of five runs).

[![Five-run medians with the original reference binaries. Bee 77.79 ms, Rust 1,203.69 ms, Go 1,632.51 ms, Node.js 3,304.12 ms.](experiments/levenshtein/results/main-ee3119e0/timings.svg)](experiments/levenshtein/results/main-ee3119e0/README.md)

On these short ASCII words, Bee used SSE2 to compare up to 16 pairs at once.
The reference programs compared one pair at a time. By median wall time,
the Rust program took **14.3× as long** with fresh builds and **15.5× as long**
with the original reference binaries.

[Results and raw timings](experiments/levenshtein/results/main-ee3119e0/README.md) · [Bee source](experiments/levenshtein/bench-10000.bee) · [Reproduce the benchmark](experiments/levenshtein/README.md#reproduce)

## Execution and libraries

The [standalone Preview compiler](experiments/toolchain/README.md) is written in Bee.
It compiles a subset of the language, including its own source. Its virtual machine
and archive tools use Go. A [Hive archive](experiments/toolchain/README.md#preserve-a-project-before-it-changes)
can keep a program with the compiler that built it.

The hosted `b` command can call supported functions from Python, Node.js, Go,
Rust and .NET. This example declares the units and expected result of a Python call.

```bee
use py:b_examples.aviation as aviation
foreign aviation.fuel_burn(Duration[h]) -> Volume[gal]
example aviation.fuel_burn(2 h) == 19 gal within 0.001 gal
```

Save this as `flight.bee` and run `b check flight.bee --library-examples` to
check the installed library after an upgrade.

[Supported imports](docs/language-tour.md#execution-and-libraries) · [Library checks](docs/library-examples.md) · [Units and currencies](docs/units.md)

## Examples

| Project | What to look for |
| :--- | :--- |
| [Payment journal](examples/payment-reconciliation/README.md) | Catch two incorrect entries even when the balance is right. |
| [Subtitle timing](examples/cue-duration-audit.bee) | Count short cues and add up the missing milliseconds in one pass. |
| [Pollen](design/pollen/README.md) | Build an interactive colour and typography gallery in Bee. |
| [Compiler](bootstrap/README.md) | Follow a source file from tokens to a checked program. |

## Project

Bee is experimental. [Source editions](docs/compatibility.md) pin the language
rules a project uses. The [compiler coverage report](experiments/toolchain/COVERAGE.md)
tracks which programs the Preview compiler can build.

[![Source by language at 9f73c37. Bee accounts for 11.2% of measured source bytes and 6.6% in the toolchain directories.](docs/source-breakdown.svg)](docs/source-breakdown.md)

[Source breakdown](docs/source-breakdown.md) · [Architecture](docs/architecture.md) · [Experiments](docs/experiments.md) · [Roadmap](docs/roadmap.md) · [MIT license](LICENSE)
