# Seven workloads on the integrated B release

All 42 timed invocations passed on Linux x86-64 on 1 December 2026. Each of
seven workloads ran three times through B and three times through a direct
caller. Each invocation matched its oracle and stayed within its registered
time and memory budgets. The table shows the largest observation per column.

| Workload | B seconds | Direct seconds | B MiB | Direct MiB | Budget per invocation |
|---|---:|---:|---:|---:|---|
| NumPy integer dot | 1.614 | 0.088 | 122.8 | 83.7 | 5 s, 300 MiB |
| SciPy moving maximum | 1.746 | 0.360 | 190.8 | 172.0 | 7 s, 450 MiB |
| pandas CSV and sums | 2.227 | 0.429 | 121.6 | 85.6 | 8 s, 450 MiB |
| npm semver | 0.491 | 0.168 | 137.7 | 65.8 | 12 s, 512 MiB |
| .NET regex replacement | 0.406 | 0.177 | 160.6 | 80.8 | 12 s, 512 MiB |
| Go Unicode rune count | 0.445 | 0.063 | 114.0 | 19.4 | 12 s, 512 MiB |
| Rust string replacement | 0.484 | 0.023 | 131.1 | 10.4 | 12 s, 512 MiB |

Collection used a detached worktree at local commit
`233acecd4baa20f365ccf65c6cd0f4f2a2582d38`. Its Git tree and that of the
[published release revision](https://github.com/Jtensetti/B/commit/d77ba5a6eb94a17db598e27c5e289701f150d185)
both resolve to `e954e4c4f0c56744a7d8df7e98c34e5c5cfac6f3`. The three drivers
ran sequentially after the release test suite finished. The scientific driver
records the process peak RSS from Linux wait4. The other drivers sample summed
process-tree RSS, which can count shared pages twice or miss a brief peak.
Direct callers completed faster on all seven workloads. These observations cover
the selected API calls and host.

| Protocol and reproduction details | Unmodified raw output |
|---|---|
| [Scientific protocol](../PROTOCOL.md) · [Run instructions](../README.md#reproduce) | [scientific.json](scientific.json) |
| [npm, .NET and Go protocol](../hosts/PROTOCOL.md) · [Run instructions](../hosts/README.md#reproduce) | [hosts.json](hosts.json) |
| [Rust protocol](../hosts/rust/PROTOCOL.md) · [Run instructions](../hosts/rust/README.md) | [rust.json](rust.json) |
