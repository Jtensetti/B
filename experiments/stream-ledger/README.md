# Reconcile an invoice file or a stream of payments

[Series 1](PLAN.md) uses the existing invoice comparison and a second
typed schema. The separate journal checks signed control totals, counts
manual entries and balances sales against refunds in integer minor units.
It checks aggregate balance. Opposing mistakes on individual rows can cancel.

From the project root on Linux amd64, use Go 1.24.11, C, Python 3.11+,
rustc and cargo 1.100.1, with logical CPU 8 available. Cache the pinned
dependencies first. Rust is only used for the comparator.

```sh
cargo fetch --locked --manifest-path experiments/bee-rust-replacement/baseline/Cargo.toml
python3 experiments/stream-ledger/measure.py --cpu 8 --out /tmp/ledger-results
(cd /tmp/ledger-results && sha256sum -c SHA256SUMS)
```

Use a fresh output directory. To measure a historical engine, supply
`--checkout /path/to/clean/worktree`. The top-level report pins both the
probe and engine revisions. The pipe report's revision names the probes.
Each pipe child inherits the same 2 GiB virtual address limit to protect
the host from the older materializing implementation. A signal, timeout,
broken pipe or incomplete delivery fails. The RSS limit remains 32 MiB.
Every row contributes to an independently computed exact report. The
journal deliberately repeats a cycle of 10,000 entries for generation in
constant space. The native and Hive runs must consume identical bytes.
