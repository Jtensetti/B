# Typed JSON dictionaries • Linux series 2

Registered 15 December 2026 after profiling the baseline and before editing the runtime.
The QH document now contains a nested dictionary. Even an empty dictionary
forces the canonical JSON decoder for every node and atom. In a development
allocation profile on feed1000, jsonValue accounted for 305.59 of 602.85 MiB.
Test the hypothesis that extending the general document plan recovers that cost.

Use the unmodified ce935ab6f1475e2d984ebfa969361c562a0984a6 QH checkout
and the four workloads in measure.py. Include a separate warehouse batch
with 5,000 nested bins and validate it against Python's JSON library.
Build all programs as edition 0.38, Go 1.25.14 linux/amd64, CGO_ENABLED=0,
-mod=vendor -trimpath -buildvcs=false. Compare the QH pin 0181396,
main 3902a7f and a single candidate. Preserve the earlier Darwin experiment.

Rotate the three fresh processes as in series 1, one warmup then 21 samples
per arm per input. Use a small C wait4 parent for Linux peak RSS in KiB
to avoid inherited Python high water marks. Time spawn through complete
file output with a monotonic clock. Keep all runs and stderr hashes.
Require identical bytes and successful exits including warmups, all 128
positive and 16 negative verify.py comparisons and native Go tests.
A missing or failed measurement leaves the experiment incomplete.
Target at least 10% lower median latency than both baselines per workload,
no increase in nearest-rank p95 and at most 5% median peak RSS growth.
Do not rerun or substitute failed workloads. These are isolated process
measurements, excluding networking, drawing and user interaction.

## Further independent gates

For each target architecture, freeze toolchains, hardware, language editions,
test inputs and reference implementations before data collection. Record failures
and exclusions. Qualify each row separately on three consecutive candidates.
No data here establishes the following broader targets.

| Area | Acceptance on a held-out suite |
| --- | --- |
| Correctness and stability | Replay all historical editions, preserved snapshots and invalid fixtures with zero semantic or diagnostic differences. Require a separate 10% replay time win at parity. |
| Safety | Zero unexpected exits or contract violations over one million bounded generated cases and independent review. Require 10% lower isolation overhead than the strongest equivalently protected reference. |
| Expressiveness and change cost | For the same 30 unseen changes, compare edited logical statements, maintenance time and defects separately. Reduce each nonzero median by 10% without new failures. |
| Human and AI development, debugging, tooling | For each cohort separately, at least 30 blinded paired tasks. All acceptance tests must pass. Reduce median task time, p95 diagnostic latency and median recovery time each by 10%. |
| Libraries and interoperability | Pass every registered round trip for Unicode, nulls, errors, buffers and version changes. Reduce median and p95 boundary cost by 10%. |
| Build, start, throughput, latency, memory and energy | On each external workload, beat the best matching implementation by 10% for each individual metric, including p95 latency. Use at least 30 paired runs per workload and randomized order. |
| Portability, distribution and reproducibility | Offline clean installation and byte-identical rebuild on every target, 10% lower artifact size and time to first useful output. |

Use the frozen external Levenshtein workload at 8d94524792ac2f5fd6cc6eed0a78160c7e2de815
and add unrelated, versioned real workloads before claiming general performance.
Compare equivalent algorithms and optimizations in Rust, C/C++, Go, Swift,
C#, Python and TypeScript where available. Missing competitors stay open.
