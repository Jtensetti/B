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
