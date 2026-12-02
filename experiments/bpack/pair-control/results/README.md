# Identical-command timing results

[Run 46852097108](https://github.com/Jtensetti/B/actions/runs/46852097108) completed the [registered control](https://github.com/Jtensetti/B/commit/bd932ffd1b6d4d5396bc29e2f1576c9397d473ad) on attempt one following its [sole start](https://github.com/Jtensetti/B/commit/e54c17ce07df009eea0a45213b69cbd7888ca277). Each lane launched the same native SHA-256 program twice per pair. All 168 invocations returned the independently calculated digest. In 24 of the 84 pairs the execution labelled comparison took more than 1% longer after readiness than its identical reference.

| Native platform and full observations | Pairs exceeding 1% | Registered pairs |
|---|---:|---:|
| [Linux x86-64](linux-amd64.json) | 0 | 14 |
| [Linux ARM64](linux-arm64.json) | 0 | 14 |
| [Windows x86-64](windows-amd64.json) | 7 | 14 |
| [Windows ARM64](windows-arm64.json) | 5 | 14 |
| [macOS x86-64](macos-amd64.json) | 7 | 14 |
| [macOS ARM64](macos-arm64.json) | 5 | 14 |

Each JSON file is the original recipient report, including both observations and their order. The control demonstrates that differences beyond the threshold can occur without a package on four of these runners. It cannot attribute a particular package overrun to scheduling or remove it from the official cost verdict.
