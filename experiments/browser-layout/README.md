# Measuring layout in Queen’s Hive

[Protocol](PLAN.md) · [Frozen workload and thresholds](measure.py) · [Independent output checks](verify.py)

The browser sends a document to a separate Bee process. These tests include
reading the model, computing styles, constructing tracks, emitting commands
and process startup. They exclude networking, HTML parsing, JavaScript and
drawing. The two feeds share a template. The browser caps the 1,000-story
feed at 19 CSS rules. None of the four inputs is a live site.

## Results on Apple Silicon

The [measured engine](https://github.com/Jtensetti/B/commit/01813963b384b96652f0e5cf07e6346c2614b17c)
ran the unchanged layout program **2.39× as fast** as the previous Bee main
(geometric mean of four median time ratios). Both builds used edition 0.38.
Process output matched byte for byte in all 180 timed trials and 12 warmups.
Each cell reports median wall time in ms and median peak RSS in MiB across
15 fresh processes on one macOS 15.8.3 arm64 runner with Go 1.27.4.

| Workload | Browser pin d1deca2 | Bee 26aab2a | Bee 0181396 | Speedup vs 26aab2a | RSS reduction vs 26aab2a |
| --- | ---: | ---: | ---: | ---: | ---: |
| 150 stories | 50.01 / 17.23 | 47.24 / 17.61 | 22.74 / 12.09 | 2.08× | 31.3% |
| 1,000 stories | 256.55 / 59.42 | 246.11 / 60.30 | 92.13 / 24.50 | 2.67× | 59.4% |
| Deep article | 162.76 / 47.22 | 141.34 / 48.25 | 63.09 / 20.23 | 2.24× | 58.1% |
| 100 grids | 245.22 / 42.39 | 249.96 / 43.09 | 94.47 / 20.05 | 2.65× | 53.5% |

[Raw measurements](results/0181396.json) · [Run and browser tests](https://github.com/Jtensetti/B/actions/runs/49105398790)

All 128 generated documents met their selected layout assertions. All 16
invalid inputs failed with the expected error class and no stdout. The
three engines agreed on stdout, stderr and exit code. All 33 browser tests
passed on the hosted Mac. These comparisons cover the registered workload
and one host. They do not measure other languages or development costs.

The interpreter now shares field names across records, reuses small local
frames and validates canonical immutable arguments without copying them.
A bounded decoder handles nested typed records and lists. Unexpected input
returns to the existing parser and guard to preserve diagnostics.

## Reproduce

Use the full history of B, Python 3.15 and Go 1.27.4 on an Apple Silicon Mac
where `/usr/bin/time -l /usr/bin/true` reports a positive resident set size.
Use a fresh output path. From the repository root run

```sh
git clone https://github.com/Jtensetti/queens-hive.git ../queens-hive
python3.15 experiments/browser-layout/measure.py ../queens-hive layout.json \
  --candidate "$(cat experiments/browser-layout/candidate.txt)"
```

The driver builds all three engines from Git archives. A new candidate
file on a development branch runs the same driver in Actions and retains
the report. The verification step compares 128 generated documents and 16
invalid inputs against both references, tests specific drawing properties,
then runs the browser tests. The candidate must match the engine tree at HEAD.

## Observations

The [first attempt](results/927a4ee.json) is invalid. The local execution
environment denied `sysctl kern.clockrate` to macOS time. Every wrapper
exited 1, and all 192 peak RSS fields are missing (represented by zero).
The matching output digests do not qualify this run. The same environment
prevented QuickJS from initializing its sandbox on both the base and candidate.
The eight page and command tests passed. The full browser suite requires a host
that permits the child process to set up its sandbox.

## Linux • documents containing dictionaries

The newer [Queen’s Hive source](https://github.com/Jtensetti/queens-hive/tree/ce935ab6f1475e2d984ebfa969361c562a0984a6)
includes a nested text dictionary for colors. Even an empty palette caused the
previous runtime to decode every node and atom through the generic JSON reader.
[628d879f](https://github.com/Jtensetti/B/commit/628d879f5d884a0b9cd986594250a4cd321f06bc)
allows text-keyed dictionaries inside typed documents. It keeps insertion
order and defers duplicate keys, type mismatches and invalid syntax to the
canonical reader. The same change supports a separate inventory workload
with 5,000 bins, checked against Python's JSON library.

The [Linux protocol](DICTIONARIES.md) **missed one target**. Grid p95 was
4.46% higher than main, although below the browser pin. Candidate grid trials
2 and 11 took 267.12 and 268.84 ms. Both count. With 21 timed observations
p95 is the second slowest result. The sample cannot explain the cause.
Profile those tail delays on a dedicated host before a new candidate.

Each cell gives **median ms / p95 ms / median peak MiB**. All three builds
used the same edition 0.38, Go 1.25.14 linux/amd64 on a shared AMD EPYC 9V74
host, 15 December 2026. Compare columns only within this experiment.

| Program | Browser pin 0181396 | Main 3902a7f | Candidate 628d879f |
| --- | ---: | ---: | ---: |
| 150 stories | 64.72 / 76.39 / 12.59 | 63.77 / 80.32 / 11.87 | 43.69 / 50.97 / 10.62 |
| 1,000 stories | 322.29 / 430.20 / 38.21 | 301.12 / 331.95 / 36.44 | 190.01 / 241.80 / 26.24 |
| Deep article | 251.47 / 340.76 / 31.09 | 258.88 / 293.72 / 30.19 | 143.46 / 152.35 / 19.49 |
| 100 grids | 257.58 / 289.66 / 26.21 | 230.79 / 255.71 / 23.94 | 167.44 / 267.12 / 19.24 |
| Warehouse | 53.19 / 84.65 / 21.46 | 52.21 / 73.14 / 21.74 | 19.56 / 22.47 / 14.74 |

[All 315 samples and 15 warmups](results/628d879f.json) agreed byte for byte
within each workload. The three builds also agreed on all 128 generated cases
and 16 rejected inputs. Native Go tests including the race detector, go vet
and 18 QH page tests passed. With Lark 1.3.1 installed, the historical
replay executed 491 cases and checked one web diagnostic across 38
editions with zero differences. These timings
cover fresh processes, including input and output. They cannot establish
browser frame time, rendering quality or a lead over other languages.

To reproduce with full repository histories, Python 3.12.16 and a C compiler:

```sh
python3 experiments/browser-layout/dictionaries.py ../queens-hive linux-results.json --candidate 628d879f5d884a0b9cd986594250a4cd321f06bc
```

[Independent warehouse comparison against Go, CPython and Node](warehouse/README.md) includes all samples and the missed latency and memory targets.

## Portable Hive replay, 15 December 2026

[Locked runner and receipts](https://github.com/Jtensetti/B/commit/9bb5d948f301f6f10454f962cfd0bf7695c711d9) · [Raw builds and runs](results/hive-c8e67d3c.json) · [Small dictionary results](warehouse/INLINE.md)

The standalone Linux amd64 executables from [628d879f](https://github.com/Jtensetti/B/actions/runs/49492225077/artifacts/16856169616)
and [c8e67d3c](https://github.com/Jtensetti/B/actions/runs/49496880181/artifacts/16859301709)
each built [Queen’s Hive 7a34574](https://github.com/Jtensetti/queens-hive/commit/7a34574ae4cfe31235f698ad9c0f631154ef9d49)
commands and page programs in two fresh source directories, one with
spaces in its name. Within each program all four archives were identical.
The command archive was 1,913 bytes and the layout archive 12,704 bytes.
Each archive was verified with no declared external requirements and run
by both executables after removal of its build tree. All 16 runs matched
the independently captured native output for the colon query or the
150-card document under edition 0.38. These are portable Bee program
archives. Their sizes exclude the interpreter and the rest of the app.

The runner uses an empty PATH and a fresh working directory and HOME
per replay. It does not isolate the network or remove the host OS.
Other programs, untested inputs and other operating systems remain open.
The experimental macOS arm64 compiler is [available here](https://github.com/Jtensetti/B/actions/runs/49496880181/artifacts/16859056715).
The downloaded Mach-O binary has SHA-256
`9719843708651c5ebd8bda35d9e3e6aa6f0fa26dec4ac536f70d85b3ae8ffeff`.
The replay above ran only on Linux.

Use the two linked Linux executables in order with execute permission,
a full QH Git history and Python 3.12.16 from the Bee repository root.

```sh
python3 experiments/browser-layout/hive_replay.py ../queens-hive ./pin/bvm ./candidate/bvm hive-local.json
```
