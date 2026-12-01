# Large inputs through the npm, .NET and Go bridges

B called three unmodified public library operations through its hosted CLI. For
each workload the B program and a direct caller processed identical input and
produced the exact expected bytes. All three invocations per caller passed the
registered wall-time and memory budgets on Linux x86-64.

| API | Input | B wall time | Direct wall time | B sampled RSS | Direct sampled RSS |
|---|---|---:|---:|---:|---:|
| npm semver 7.8.5, maxSatisfying | 131,072 distinct versions | 0.455 s | 0.156 s | 137.5 MiB | 65.8 MiB |
| .NET Regex.Replace | 524,288 replacements | 0.508 s | 0.127 s | 160.7 MiB | 80.8 MiB |
| Go utf8.RuneCountInString | 2,097,152 Unicode scalar values | 0.445 s | 0.052 s | 114.3 MiB | 16.0 MiB |

Values are maxima over three runs on the fixed compiler revision. Each
invocation had budgets of 12 seconds and 512 MiB. The [protocol](PROTOCOL.md)
was published in commit `386f1ac087ae96472b1449f6857c65866d25e833`
before the first measurements. The [initial collection](results.json) used a
development checkout with concurrent work. Before looking at those outcomes
we chose to repeat the whole collection in a detached worktree at the exact
protocol commit. The table uses that [fixed-source replication](results-frozen.json).
Both collections retain all 18 invocations, including library versions, output
hashes and the six samples per workload. The machine reported an AMD EPYC
9V74 processor.

The direct paths were faster and used less measured memory on every workload.
The npm example uses a third-party library. The other two operations come from
the host standard libraries. These measurements exercise large *inputs*, not a
package's entire API. They include startup, parsing and bridge serialization.
They exclude toolchain installation, builds for the native hosts and the tiny
warmup. The footprint is the maximum sampled sum of resident pages across the
process tree. Shared pages may appear twice and a short peak may fall between
samples.

## Reproduce

Use a 64-bit Linux host with Python and the project installed, Node, npm, Go
and the .NET 10 SDK. From the repository root:

```sh
npm ci --prefix experiments/node-interop --ignore-scripts --no-audit --no-fund
DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 \
  python experiments/large-library-workloads/hosts/run.py --out /tmp/host-workloads.json
```

The driver generates input in a temporary directory, builds the direct callers
and compares stdout with independently constructed expected bytes on each run.
The process exits unsuccessfully if setup, correctness, time or RSS checks fail.
