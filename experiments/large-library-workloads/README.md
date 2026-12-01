# Large library workloads through B

The [integrated release replay](integration/README.md) records all 42 timed
invocations across seven workloads in Python, npm, .NET, Go and Rust.

The hosted B CLI called NumPy, SciPy and pandas directly on inputs of one to
four million elements or rows. All nine B invocations and all nine direct
Python controls produced the expected results within their registered wall-time
and peak-memory budgets.

| Workload | B maximum seconds | Python maximum seconds | B maximum MiB | Python maximum MiB | Budget per invocation |
|---|---:|---:|---:|---:|---|
| Integer NumPy dot product | 3.208 | 0.083 | 129.9 | 82.9 | 5 seconds, 300 MiB |
| SciPy moving maximum | 3.678 | 0.464 | 199.7 | 172.0 | 7 seconds, 450 MiB |
| pandas CSV parse and column sums | 3.908 | 0.371 | 108.5 | 85.6 | 8 seconds, 450 MiB |

Each maximum is taken separately over three fresh processes on one x86-64 Linux
host. The B programs use ordinary dynamic Python imports, pass the arrays or
dataframes between actual library calls, and print only the summary values.
The direct Python programs use the same operations. Outputs are compared with
closed-form integer answers. No Python adapter implements any of the workloads
on behalf of B. Building the CSV occurs outside timing for both paths.

The figures include launching the hosted CLI and compiling the B client on each
invocation. Direct Python was faster in every pair. These trials say little about
steady-state kernel speed, safe static coverage, bytes copied, other library
interfaces or other machines. Peak memory is the Linux process high-water mark.
The Python host and the three third-party packages are required for these clients.

[Protocol frozen before collection](PROTOCOL.md) · [Original measurements and environment](results.json)

## Reusing the hosted parser's analysis

The original run recorded local commit `7d3ba85`. Its Git tree is identical
to [the public preregistration](https://github.com/Jtensetti/B/commit/56d5bc6)
(`329398d343fa81483f5c1ceabbd78d6f91d29aea`). Profiling the original
NumPy client showed fresh LALR table construction dominated CLI startup.
B now ships a small, checksummed JSON table generated from its grammar. Source
edits, changed grammar dependencies or an unavailable table select live grammar
analysis. The generator can be checked with `python scripts/freeze_parser.py --check`.

We replayed the same protocol in an isolated worktree at
[ba68e77](https://github.com/Jtensetti/B/commit/ba68e775d4ae7cc7932f83a71273b5dcf42d40ba),
copying only the registered client sources and measurement script into it.
All 18 timed invocations passed again. The table shows maxima across the three
new invocations per workload and language.

| Workload | B maximum seconds | Python maximum seconds | B maximum MiB | Python maximum MiB |
|---|---:|---:|---:|---:|
| Integer NumPy dot product | 1.549 | 0.086 | 126.1 | 82.9 |
| SciPy moving maximum | 1.682 | 0.479 | 191.9 | 171.9 |
| pandas CSV parse and column sums | 2.034 | 0.370 | 120.5 | 85.6 |

Each B client finished sooner in the new series. The pandas client's measured
peak RSS rose from 108.5 to 120.5 MiB. All measurements include startup and
on-host variation. An earlier exploratory run against an uncommitted development
checkout also passed all 18 invocations and is kept separately.

[Isolated post-change results](results-parser-tables.json) · [Development results](results-development.json)

## Other library hosts

The [npm, .NET and Go workloads](hosts/README.md) and the [Rust workload](hosts/rust/README.md) record their own protocols, budgets and paired measurements. The seven workloads together cover five ecosystems on x86-64 Linux.

## Reproduce

From the repository root on 64-bit Linux, with Python 3.12 and these packages
available, run the following in a virtual environment.

```sh
python -m pip install -e . numpy==2.3.5 scipy==1.17.0 pandas==2.2.3
python experiments/large-library-workloads/run.py --out /tmp/b-large-library-run.json
```

The runner exits successfully only when all 18 invocations finish within budget
and match their exact oracles. Reruns write a new result to the selected path.
They retain the original registered observation in this directory.
