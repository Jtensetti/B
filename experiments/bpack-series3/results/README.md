# Sealed delivery and cost, series 3

**Condition 2 failed on one of 54 package/platform combinations. Condition 3 failed on all 54.** The [registered protocol](../PROTOCOL.md) was committed at [8c49af3](https://github.com/Jtensetti/B/commit/8c49af376346bea7f51ad5baf0771876d0c183cc). The [sole start marker](https://github.com/Jtensetti/B/commit/52d6d273b612d3106dd3fb094434d2c217ca8837) triggered [run 46836781587](https://github.com/Jtensetti/B/actions/runs/46836781587), attempt 1. The scorer ran after all six recipients finished. No case or job was rerun.

All nine programs built on all six native systems. Each group of six recipients received the same archive for its application. All six positive and six negative network controls behaved as required after the runtime upgrades. Every individual offline launch returned its expected answer. All 756 timed pairs gave the right result for both the packaged and direct executable. Of 132 concurrent starts, 131 returned the expected answer. On Windows ARM64, one of four NumPy processes starting from the same empty cache exited before readiness. Windows denied the rename of a private staging directory into the final target cache path. The other three processes succeeded.

| Platform | Correct delivery rows | Cost rows within every limit | Individual overruns | Unavailable comparisons |
|---|---:|---:|---:|---:|
| linux-amd64 | 9/9 | 0/9 | 110 | 0 |
| linux-arm64 | 9/9 | 0/9 | 112 | 0 |
| windows-amd64 | 9/9 | 0/9 | 190 | 0 |
| windows-arm64 | 8/9 | 0/9 | 209 | 0 |
| macos-amd64 | 9/9 | 0/9 | 162 | 0 |
| macos-arm64 | 9/9 | 0/9 | 134 | 0 |

| Registered metric | Comparisons exceeding the limit | Comparisons made |
|---|---:|---:|
| Cold startup | 325 | 378 |
| Warm startup | 175 | 378 |
| Elapsed time after readiness | 297 | 756 |
| Peak process-tree RSS | 120 | 756 |
| Format size | 0 | 54 |

Every absent, incorrect or over-budget observation counted against the registered endpoint. All 2,268 timed and memory comparisons and 54 format comparisons were available. Each overrun, its direct baseline and its permitted ceiling appears in [overruns.csv](overruns.csv). The [score table](scores.json) retains all 54 verdicts. The [delivery inventory](deliveries.json) records the package digests, verified native selectors, producer versions and exact size components. The pure package had the largest format fraction at 1.710%.

The [original CI evidence ZIP](series3-evidence.zip) contains the unchanged six individual recipient reports, assembly receipts, scores and CSV. GitHub artifact ID 15583733518 and SHA-256 `b18de5ba0d89dfd52e145f4732e1ce414e0801ab67781a79ec095fddcafb9cb1` identify these bytes. Future engineering changes cannot change either verdict.
