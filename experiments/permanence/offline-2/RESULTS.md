# Offline pure B, supplement 2

**Passed. All six native platform lanes passed: 54 of 54 B commands and 36 of 36 environment controls.** The [registered protocol](PREREGISTRATION.md) was published in [`78757593`](https://github.com/Jtensetti/B/commit/78757593feb86d4bf883fa694e537d6c23b89858). The [measurement](https://github.com/Jtensetti/B/actions/runs/46634555519) ran on [`3d123d3e`](https://github.com/Jtensetti/B/commit/3d123d3e935e219ec6276e05d265ee6b78457b96), attempt 1. That commit adds only `START` to the registering commit, and `START` contains the parent's full SHA. No job was rerun.

| Native platform | Verdict | Environment controls | B commands passed / planned | Raw report |
|---|---|---:|---:|---|
| linux-amd64 | passed | 6/6 | 9/9 | [JSON](observations/offline-2-linux-amd64.json) |
| linux-arm64 | passed | 6/6 | 9/9 | [JSON](observations/offline-2-linux-arm64.json) |
| windows-amd64 | passed | 6/6 | 9/9 | [JSON](observations/offline-2-windows-amd64.json) |
| windows-arm64 | passed | 6/6 | 9/9 | [JSON](observations/offline-2-windows-arm64.json) |
| macos-amd64 | passed | 6/6 | 9/9 | [JSON](observations/offline-2-macos-amd64.json) |
| macos-arm64 | passed | 6/6 | 9/9 | [JSON](observations/offline-2-macos-arm64.json) |

- **Controls.** On every lane the unrelated probe reached the numeric endpoint and started the driver's Python in its unrestricted environment (status 0). Under the measured restrictions both future B binary paths, the engine and the linked product, got status 41 for both the network attempt and the interpreter launch.
- **Commands.** Each of the nine registered commands exited 0, in registered order. Its stdout matched the frozen [`cases.json`](cases.json) byte for byte: `62.0` for the 0.20.1 unit program, `[-5,0,22]` for the 0.37 ledger, `-25` for the unmarked v2 BIR, and `3` and `0` for the standalone linked product. These outputs were also compared against `cases.json` independently of the driver's own `passed` field when the reports were published.
- **Scope.** This supplement adds the offline evidence that the [historical registration](../RESULTS.md) left open on Windows and macOS. The 36-edition, 485-program replay keeps its own separately registered verdict on all six platforms. [Supplement 1](../offline-1/RESULTS.md) remains failed in the record.

The [artifact manifest](observations/manifest.json) records the six GitHub job and artifact identifiers, the original ZIP SHA-256 values, which match GitHub's artifact digests, and the SHA-256 of each extracted report. The artifacts expire on 2027-03-01. The extracted reports are committed here.
