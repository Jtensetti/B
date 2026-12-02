# Windows launcher memory results

All 28 native program launches returned checksum 1,069,547,520 and forwarded exit code 17. In every one of the 14 baseline/changed pairs, the waiting launcher's resident memory at 300 ms and the sampled peak resident memory of the entire process tree both fell. The [registered protocol](https://github.com/Jtensetti/B/commit/81dee23cd1eaba50abe686ddc8f6ce9ed6ecc068) ran once on [both native Windows architectures](https://github.com/Jtensetti/B/actions/runs/46859992615).

| Platform and all 7 pairs | Waiting launcher RSS before | Waiting launcher RSS after | Sampled peak tree RSS before | Sampled peak tree RSS after |
|---|---:|---:|---:|---:|
| [Windows x86-64](amd64.json) | 8.45–8.68 MiB | 0.60–0.62 MiB | 22.71–23.05 MiB | 14.80–14.91 MiB |
| [Windows ARM64](arm64.json) | 9.21–9.34 MiB | 0.62–0.66 MiB | 24.57–24.73 MiB | 15.94–16.12 MiB |

Private committed bytes at the same hold remained around 13 MiB on both builds. Some paired startup and compute-to-exit times increased. For example, on x86-64 in pair two, startup went from 79.4 ms to 107.6 ms. On ARM64 in pair two, the compute request through process exit went from 8.2 ms to 11.0 ms. Each receipt retains the 50-ms, 150-ms and 300-ms snapshots, complete process trees, timings, architecture and binary digests. This diagnostic uses a single new application and gives no verdict on the registered package cost matrix.

Both reports retain the exact bytes published by Actions. Artifact 15592134421 (x86-64) had ZIP SHA-256 `04e9d405c9aeaa3e27282ad15bcd95fe07097c892c8e18fa964680d68a7a79ad`. Artifact 15593466108 (ARM64) had ZIP SHA-256 `926c411216b04d16b9cd66ed0df97c5468b116663b1fa1b288037abdb2d5a489`.
