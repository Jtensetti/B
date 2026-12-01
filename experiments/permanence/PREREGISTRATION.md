# Pre-registration: permanent meaning and owner-controlled library swaps

Committed before the measurement it describes. Results will be added in [RESULTS.md](RESULTS.md), whatever they are. This study measures conditions 1 and 4 of the goal in [docs/vision.md](../../docs/vision.md).

## What is measured

**Condition 1, permanent meaning.**

- **Corpus.** The corpus is exactly what `python -m scripts.replay_native_history --export` recovers from the frozen readers in `b_lang/editions/catalog.json` at the measured commit. Every program in it is rebuilt from its unchanged source under its own edition, and its archived BIR is executed with the standalone engine, `bvm`.
- **Pass, per platform.**
  - The corpus covers at least 36 editions and at least 485 program/edition cases.
  - The replay reports 0 differences in exit status or output, for both the rebuilt source and the archived BIR.
- **Offline.** Pure B is built and run in an empty `FROM scratch` container with `--network none` and no Python or Node. Each step must give the expected output: running archived BIR, running a sealed executable, and building a program and a library with the edition reader.

**Condition 4, owner-controlled swaps.**

- **Swaps.** The ten breaking library swaps M01–M10 defined in [run_benchmark.py](../immortal-compat/run_benchmark.py) at the measured commit.
- **Pass, per platform**, for every swap:
  - The sealed capsule and native executable run correctly after the old library is deleted.
  - The raw breaking v2 upgrade is refused, and the capsule and executable are left byte-for-byte unchanged and still run.
  - The upgrade through the checked adapter succeeds with 0 bytes changed in the client.
- **Interrupted and concurrent swaps.** These tests must pass on every platform: `test_capsule_cli_preserves_outputs_until_verified`, `test_interrupted_native_publication_retries_without_client_edits` and `test_competing_capsule_upgrades_revalidate_current_revision`.

## Platforms

Six platforms, each in the CI job `native` of `.github/workflows/native-engine.yml`:

- linux-amd64 and linux-arm64,
- windows-amd64 and windows-arm64,
- macos-amd64 and macos-arm64.

The offline container step runs on the two Linux platforms, because hosted runners offer Docker only there.

## Procedure

1. The measurement is the first complete run of that workflow on the commit that adds the collection steps. That commit directly follows this registration. Each platform uploads a `permanence-<platform>` artifact: the replay summary, the swap observations and markers for the offline and swap-test steps.
2. `python experiments/permanence/collect.py RUN_ID` downloads those artifacts and writes `results.json`. A condition passes only if every platform passes every check listed above.
3. A job that fails before the first measurement step (checkout, toolchain setup or engine build) may be rerun once, and the rerun is reported. A failure in a measurement step is a result, not a reason to rerun. A failed condition is tried again only in a new registration with new cases.
