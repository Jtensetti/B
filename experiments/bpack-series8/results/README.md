# Sealed delivery and cost, series 8

**Sealed delivery passed all 54 combinations. Cost passed one of 54 and failed overall.** The [registration](https://github.com/Jtensetti/B/commit/3498c0d97fbe0fa6f8c09fa8db7375aded4a901f) fixed the programs, engines, answers, schedule and budgets before the [single start](https://github.com/Jtensetti/B/commit/4bb11d23fa23143316ed7c4eca1e6ab405b6ca0a). The grader opened the answers after all six recipients completed [run 46881073938](https://github.com/Jtensetti/B/actions/runs/46881073938), attempt one.

All six sealers produced all nine programs. Each recipient obtained the same universal archive for each program on its first transfer and verified its SHA-256. All 54 rows selected native execution and returned the registered output offline, including 54/54 warmups, 756/756 direct/package pairs and 132/132 concurrent launches. All six recipients passed both network controls with the upgraded ambient runtimes. The Windows setup recorded 28 transient cache-retirement errors on x86-64 and 54 on ARM64. The registered preparation completed before each measured launch.

| Platform | Correct deliveries | Rows within every cost limit | Individual overruns | Unavailable comparisons |
|---|---:|---:|---:|---:|
| Linux x86-64 | 9/9 | 0/9 | 112 | 0 |
| Linux ARM64 | 9/9 | 1/9 | 70 | 0 |
| Windows x86-64 | 9/9 | 0/9 | 166 | 0 |
| Windows ARM64 | 9/9 | 0/9 | 156 | 0 |
| macOS x86-64 | 9/9 | 0/9 | 148 | 0 |
| macOS ARM64 | 9/9 | 0/9 | 128 | 0 |

| Metric | Above ceiling | Unavailable | Registered |
|---|---:|---:|---:|
| Cold startup | 281 | 0 | 378 |
| Warm startup | 187 | 0 | 378 |
| Elapsed time after readiness | 295 | 0 | 756 |
| Peak process-tree RSS | 17 | 0 | 756 |
| Format size | 0 | 0 | 54 |
| **Total** | **780** | **0** | **2,322** |

The Rust application on Linux ARM64 met every limit across all fourteen pairs. All nine archives met the format ceiling. The highest format overhead was 1.310% for pure B. The largest cold-start excess was pandas on macOS x86-64, pair four. The direct application started in 856.63 ms and the package in 2,417.62 ms. The limit was 956.63 ms.

The [54 row verdicts](scores.json), [complete overrun ledger](overruns.csv) and [assembler inventory](deliveries.json) are exact bytes from the grader. The [original evidence archive](series8-evidence.zip) also contains six raw recipient records and six transfer receipts. GitHub artifact 15608381905 has SHA-256 `3650a6f39c05015ea26bc1a557763e07a33f47c235867410540a0aeac5ad0d65`. The workflow and study clients ran once under the fixed schedule.
