# Sealed delivery and cost, series 5

**Condition 2 failed on one of 54 delivery rows. Condition 3 failed on all 54.** The [registration](https://github.com/Jtensetti/B/commit/ab14682fde4e1e7621d87e0b1720fcda808ed6d8) locked nine new programs and their answers. The [single start](https://github.com/Jtensetti/B/commit/44d5fbbd96732b3de2252602b0754ed093a517bf) triggered [run 46857935855](https://github.com/Jtensetti/B/actions/runs/46857935855), attempt one. The grader opened the answers after all six recipients finished.

All six producers sealed all nine programs. All 54 delivered copies matched their registered universal package's size and SHA-256 on the first transfer. Every recipient selected native machine code and passed both network controls with the upgraded ambient runtimes. All 54 individual offline launches and all 132 concurrent starts returned the correct answer. The timed schedule produced 745 complete, correct pairs out of 756.

On Windows ARM64, npm completed the individual launch and three cold pairs. Before recording pair four, the runner encountered a Windows file-sharing error. The remaining eleven pairs and the warmup were absent. This is a failure under the registered rule. Every cold and warm npm burst on that machine succeeded. The raw record preserves the three observed pairs. The locked grader marked all 42 timed cost comparisons for the incomplete row unavailable. No client, observation or platform was rerun.

| Platform | Correct delivery rows | Cost rows within every limit | Individual overruns | Unavailable comparisons |
|---|---:|---:|---:|---:|
| Linux x86-64 | 9/9 | 0/9 | 113 | 0 |
| Linux ARM64 | 9/9 | 0/9 | 102 | 0 |
| Windows x86-64 | 9/9 | 0/9 | 180 | 0 |
| Windows ARM64 | 8/9 | 0/9 | 169 | 42 |
| macOS x86-64 | 9/9 | 0/9 | 157 | 0 |
| macOS ARM64 | 9/9 | 0/9 | 142 | 0 |

| Metric | Above ceiling | Unavailable | Registered |
|---|---:|---:|---:|
| Cold startup | 323 | 7 | 378 |
| Warm startup | 176 | 7 | 378 |
| Elapsed time after readiness | 283 | 14 | 756 |
| Peak process-tree RSS | 81 | 14 | 756 |
| Format size | 0 | 0 | 54 |
| **Total** | **863** | **42** | **2,322** |

The largest cold-start excess occurred on macOS x86-64 with npm, pair three. The direct application started in 243.33 ms. The package took 3,387.91 ms against a ceiling of 343.33 ms. All packages met the format limit. Pure B had the highest fraction at 1.511%.

The [row verdicts](scores.json), [overrun and missing-comparison ledger](overruns.csv) and [assembler inventory](deliveries.json) are byte-for-byte copies from CI. The [original evidence archive](series5-evidence.zip) contains all six raw recipient records, all six transfer receipts and those three files. GitHub artifact 15594103504 has SHA-256 `184b16000f46ded72f033176f476818b84e625a33030eedbe337a8b985b3a2bf`.
