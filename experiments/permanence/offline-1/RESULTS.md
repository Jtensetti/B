# Offline pure B, supplement 1

**Failed. 5 of six platform lanes passed.** The [registered protocol](PREREGISTRATION.md) was published in [`927c72d6`](https://github.com/Jtensetti/B/commit/927c72d6d60f2af1577f93f7a5b538e621d6fc36). The [measurement](https://github.com/Jtensetti/B/actions/runs/46631633455) ran on [`91424833`](https://github.com/Jtensetti/B/commit/91424833e7822eb9c2ce898a6d5907d102cd0896), attempt 1. No job was rerun.

| Native platform | Verdict | B commands passed / planned | B commands attempted | Raw report |
|---|---|---:|---:|---|
| linux-amd64 | passed | 8/8 | 8 | [JSON](observations/offline-1-linux-amd64.json) |
| linux-arm64 | passed | 8/8 | 8 | [JSON](observations/offline-1-linux-arm64.json) |
| windows-amd64 | passed | 8/8 | 8 | [JSON](observations/offline-1-windows-amd64.json) |
| windows-arm64 | failed | 0/8 | 0 | [JSON](observations/offline-1-windows-arm64.json) |
| macos-amd64 | passed | 8/8 | 8 | [JSON](observations/offline-1-macos-amd64.json) |
| macos-arm64 | passed | 8/8 | 8 | [JSON](observations/offline-1-macos-arm64.json) |

Windows ARM64 verified both unrestricted controls. Its PowerShell ProcessMitigations module then failed to load while setting up child-process isolation. No B command ran on that lane. On Linux the Python-spawn controls failed because the chroot lacked /dev/null, before the helper reached the executable. That chroot also contained no Python or Node installations.

The [artifact manifest](observations/manifest.json) records the six GitHub job and artifact identifiers, original ZIP hashes and SHA-256 of each extracted report.
