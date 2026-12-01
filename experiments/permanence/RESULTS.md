# Results: permanent meaning and owner-controlled library swaps

The measurement is [CI run 46611675750](https://github.com/Jtensetti/B/actions/runs/46611675750). It ran on commit `4f18371`, the commit right after the [registration](PREREGISTRATION.md) `21a41a4`, in its first attempt. No job was rerun. The collected observations are in [results.json](results.json), written by [collect.py](collect.py).

**Condition 1 passes. Condition 4 passes.**

| Platform | Editions | Cases | Executed | Differences | Offline pure B | Swaps sealed / refused / adapted | Interrupted and concurrent swaps |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| linux-amd64 | 36 | 486 | 485 | 0 | passed | 10 / 10 / 10 | passed |
| linux-arm64 | 36 | 486 | 485 | 0 | passed | 10 / 10 / 10 | passed |
| windows-amd64 | 36 | 486 | 485 | 0 | not run (no Docker) | 10 / 10 / 10 | passed |
| windows-arm64 | 36 | 486 | 485 | 0 | not run (no Docker) | 10 / 10 / 10 | passed |
| macos-amd64 | 36 | 486 | 485 | 0 | not run (no Docker) | 10 / 10 / 10 | passed |
| macos-arm64 | 36 | 486 | 485 | 0 | not run (no Docker) | 10 / 10 / 10 | passed |

- **Cases.** One of the 486 recovered cases is a web-target program. On every platform it gave the registered web-target diagnostic for both its source and its BIR. The other 485 were rebuilt from unchanged source and their archived BIR was executed, with no differences in exit status or output.
- **Offline.** Pure B was built and run in an empty `FROM scratch` container with no network, Python or Node. As registered, this ran on the two Linux platforms.
- **Swaps.** On every platform, each of the ten swaps M01–M10 did three things:
  - Its sealed capsule and native executable ran correctly after the old library was deleted.
  - The raw breaking upgrade was refused, and the working capsule and executable stayed byte for byte unchanged.
  - The upgrade through the checked adapter succeeded with 0 bytes changed in the client.

The swaps and the corpus were known before registration. This study measures whether the engine keeps working on them across platforms, not whether B detects unknown faults. Detecting unknown faults is condition 5.
