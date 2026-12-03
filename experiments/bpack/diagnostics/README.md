# Isolate Hive launch cost

This is an engineering diagnostic, not a registered study or a release gate.
It runs a prepared hosted Hive and compares `bvm run` with launching the
**same executable and argument files from the same materialized cache**.
Both programs receive the same input after a known readiness line, in the
same working directory and with no language tools on PATH. An identical
direct/direct comparison shows local timing spread. Each cold package launch
starts from a distinct empty extraction cache; that is not an OS disk-cache
flush. A fixed seed shuffles pair order. The clock stops after output and
process exit, so the second measurement includes trailing process cleanup.
This does not isolate a workload from networking. Only use trusted packages.

```sh
python experiments/bpack/diagnostics/paired_launch.py ./bvm ./npm.hive \
  --ready npm-ready --expected 2135 --pairs 8 --cold 3
```

The test programs here reuse published Series 8 inputs as exploratory
fixtures, not its recipient runner or the original package bytes. Their
original answers and published results remain unchanged. The Intel macOS CI
job builds fresh hosted archives in the original 0.37 source edition with
the current Bee engine, removes the project providers, and uploads all
timings. Archive storage settings, environment and measurement procedure
differ from the registered series. Do not compare the absolute times as if
the experiment had been repeated.

## First Linux x86-64 control

Current engine baseline: `472966d8f5c8906403c9e0c11d59bdb8e911851e`.
Python 3.12 with PyInstaller 6.22.3, pandas 3.1.2 and Node 24.22.3.
All eight pairs of each kind returned the expected answer.

| Case | Cold time to ready, median | Warm wrapper minus native time to ready, median paired difference | Warm wrapper minus native after readiness, median paired difference | Identical-direct post-ready control, median paired difference |
| --- | ---: | ---: | ---: | ---: |
| [pandas](samples/linux-amd64-pandas.json) | 410.34 ms | +18.83 ms | −27.00 ms | +6.82 ms |
| [npm](samples/linux-amd64-npm.json) | 283.99 ms | +3.81 ms | −26.51 ms | −3.51 ms |

The post-ready slowdown from the published Intel Mac results did not
reproduce here. Negative differences are not evidence of a speedup. The
first target for follow-up is the cold path: separate extraction and
verification from loading the hosted runtime. For Intel Mac, use same-cache
direct/wrapped pairs first, then trace the warm Node workload only if the
post-readiness gap persists. These Linux samples neither establish an Intel
Mac cause nor qualify the performance condition.
