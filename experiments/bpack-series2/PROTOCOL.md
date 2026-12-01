# Sealed package series 2: preservation and cost on six platforms

**Draft retired before registration.** Development smoke runs used these cases and outputs. The original draft below describes the proposed design. The [replacement series](../bpack-series3/PROTOCOL.md) uses new cases.

This file registers the measurement of goal conditions 2 and 3. It is committed in the same commit that changes [STATUS](STATUS) to `registered`. The cases, harness and workflow are fixed by that commit.

## Packages

There are nine packages, sealed from [fixtures/](fixtures/) by [series.py](series.py) `seal`. All of them except `dynamic` print `ready`. Each then reads the line `compute`, runs its workload and prints one result.

| Package | What it exercises | Expected result |
|---|---|---|
| `pure` | pure B, compact form, run by the native engine | `143999352` |
| `numpy` | NumPy | `23421899505664` |
| `scipy` | SciPy (`ndimage`) and NumPy | `167424176327` |
| `pandas` | pandas and NumPy | `4999050045` |
| `npm` | npm package `fastest-levenshtein` through the sealed Node worker | `79734` |
| `go` | a local Go module through the sealed Go host | `71999998827` |
| `rust` | a local Rust crate through the sealed Rust host | `71999998827` |
| `dotnet` | a local C# project through the sealed self-contained .NET host | `71999998827` |
| `dynamic` | a Python plugin imported by name at run time (`importlib`); it prints `bpack-ready` | `1919991032` |

Concurrent starts are a separate scenario using the same packages.

## Platforms and procedure

The workflow is [.github/workflows/bpack-series2.yml](../../.github/workflows/bpack-series2.yml). It runs on these platforms:

- linux-amd64 (`ubuntu-latest`)
- linux-arm64 (`ubuntu-24.04-arm`)
- windows-amd64 (`windows-latest`)
- windows-arm64 (`windows-11-arm`)
- macos-arm64 (`macos-15`)
- macos-amd64 (`macos-15-intel`)

Each platform runs these steps:

1. Install Go 1.24, Python 3.12, Node 24, .NET 8 and stable Rust for the runner's architecture. Install NumPy, SciPy and pandas from PyPI at their versions on that day; `seal.json` records them.
2. Build `bvm` and seal the nine packages.
3. Install a second Python (3.13) that has only `psutil`, for measuring.
4. Remove the sealing Python with its libraries, the Node used for sealing, Go, Cargo/rustup and .NET. Also remove any other `python3.12`, `node`, `npm`, `go`, `cargo`, `rustc` and `dotnet` found on `PATH`. The removed paths are recorded.
5. Run `series.py measure`. Every package process gets a `PATH` with no tools, a private `HOME` and its own cache directory.

## Observations

For each package:

- **First starts.** Seven alternating pairs, `direct` then `pack` or `pack` then `direct`. Each `pack` run uses a new, empty cache.
- **Warm starts.** One warm-up `pack` run, then seven alternating pairs on that cache.
- **Two callers.** `direct` executes the identical payload, extracted by the harness, with the environment `bvm` would give it. `pack` runs `bvm run package.bpack`.
- **Quantities per run.**
  - Start: time until the ready line.
  - Runtime after start: time from sending `compute` until the result line.
  - Peak resident memory of the whole process tree, sampled every 2 ms or as fast as the platform allows.
  - Correctness of the output.

## Budgets (condition 3)

Every package on every platform must meet each of the following. There is no averaging across packages or platforms.

| Metric | Estimate | Ceiling |
|---|---|---|
| Cold (first) start | median of 7 | direct + max(10% of direct, 100 ms) |
| Warm start | median of 7 | direct + max(5% of direct, 10 ms) |
| Peak memory, first and warm | median of 7 | direct + max(5% of direct, 10 MiB) |
| Runtime after start | minimum of 14 (first and warm runs) | 1.01 × direct |
| Format overhead | (archive bytes − compressed payload bytes) / compressed payload bytes | 0.05 |
| Native execution | every native code file in the payload, and `bvm`, is for the platform's CPU; .NET IL is neutral | all |

The minimum is used for runtime after start because interference on a shared runner only adds time. The direct and packaged runs execute the same code after start. Every failed check is listed in the platform report's `overruns`.

## Preservation (condition 2)

For each platform, condition 2 holds when all of the following are true:

- every run of every package gives its expected result;
- each package gives its expected result once more with networking disabled for its whole process tree:
  - Linux: a new network namespace;
  - macOS: `sandbox-exec` with `deny network*`;
  - Windows: outbound firewall rules for `bvm` and every executable in the package cache;
  - in each case a probe that tries to connect from the same confinement must fail;
- all packages started at once from one new cache give correct results, as do four simultaneous cold starts of `numpy` and then all packages again from the shared cache;
- none of the removed tools remains on `PATH`.

## Measurement and reporting

The measurement is the first complete run of this workflow on the registering commit, on all six platforms. A job may be re-run only if it fails before the `Measure` step starts, for example in provisioning or a download. Once `Measure` has started, its result stands. The platform reports are collected into `results.json` and summarized in `RESULTS.md`, whatever they show. A failed condition is reported as failed and can only be tried again in a new registered series with new cases.
