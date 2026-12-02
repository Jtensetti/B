# Sealed delivery and cost, series 4

**Condition 2 failed on two of 54 delivery rows. Condition 3 failed on all 54.** The [prospective registration](https://github.com/Jtensetti/B/commit/e201437325eb93e0d1bbb7171b15a24bf117c651) fixed nine new applications and their answers. Its [sole start](https://github.com/Jtensetti/B/commit/a38d64cdddc95458a3f3c8ee4b062a6861518768) triggered [run 46845114902](https://github.com/Jtensetti/B/actions/runs/46845114902), attempt one. The grader opened the answers after the six recipients concluded. Every row and missing observation remains in the denominator.

All six native producers built all nine applications. All six recipients passed both network controls after the system runtime upgrades. There were 52 correct individual offline launches, 728 complete and correct timed pairs out of 756, and 128 correct concurrent starts out of 132. All 24 simultaneous NumPy launches into a shared empty cache succeeded, including the four on Windows ARM64.

The Linux ARM64 runner received an incomplete copy of the universal distribution. Its SciPy file was absent and its Rust file failed the published SHA-256 check. The concurrent launches also recorded the missing SciPy file and an invalid ZIP for Rust. The other five systems received the expected bytes and correctly ran both applications. No program, lost byte, timed pair or lane was replaced or rerun.

| Platform | Correct delivery rows | Cost rows within every limit | Individual overruns | Unavailable comparisons |
|---|---:|---:|---:|---:|
| Linux x86-64 | 9/9 | 0/9 | 112 | 0 |
| Linux ARM64 | 7/9 | 0/9 | 70 | 84 |
| Windows x86-64 | 9/9 | 0/9 | 198 | 0 |
| Windows ARM64 | 9/9 | 0/9 | 194 | 0 |
| macOS x86-64 | 9/9 | 0/9 | 154 | 0 |
| macOS ARM64 | 9/9 | 0/9 | 149 | 0 |

| Metric | Above ceiling | Missing or invalid | Registered |
|---|---:|---:|---:|
| Cold startup | 314 | 14 | 378 |
| Warm startup | 184 | 14 | 378 |
| Elapsed time after readiness | 266 | 28 | 756 |
| Peak process-tree RSS | 113 | 28 | 756 |
| Format size | 0 | 0 | 54 |
| **Total** | **877** | **84** | **2,322** |

The largest cold-start overrun was npm on macOS x86-64, pair seven. The direct application started in 261.21 ms, the package in 3,517.10 ms and the ceiling was 361.21 ms. The largest format fraction was 1.383% for pure B. The [full comparison ledger](overruns.csv) contains all overruns and missing observations. The [54 row verdicts](scores.json) and [assembly inventory](deliveries.json) accompany the [original CI evidence](series4-evidence.zip), artifact 15590845354, SHA-256 `93234c18e5483a9996f1cc667995dddf858f196dc130832e1804cf806540adfc`. This outcome is final for these nine programs.
