# Sealed package measurements

The [registered protocol](PROTOCOL.md) compares the packaged application with the same archived implementation started directly. Each direct Python control uses the identical private Python executable and libraries extracted by an independent archive reader. The baseline has already been installed. First launch includes materializing a new private cache. Warm launch reuses it. The startup clock stops at the first correct result or the plugin's ready marker.

The cases exercise pure B, NumPy on 4,194,304 integers and a Python provider which resolves a plugin by name and reads its packaged resource. The dynamic case times a second computation after the ready marker. Independent namespace/chroot checks remove the build project, ordinary system executables, Python installations and network interfaces other than loopback. The Linux system ABI and the B launcher remain available.

## Initial integrated run

[Raw initial observations](results-initial.json). The engine and the three package payload hashes are in the report. The initial local commit `5c38274` and published [8335ec6](https://github.com/Jtensetti/B/commit/8335ec6c93b4d57b6089f4aa7d64d7c8e192fbbb) have the same Git tree. The measurement harness was under development. All 60 timed invocations, all three clean filesystem runs, and both concurrent applications returned the expected values. ARM64 under QEMU also ran the portable pure program. Both hosted x86-64 packages correctly reported that an ARM64 target was unavailable.

| Workload | First startup, direct / package | Warm startup, direct / package | Package alone | Format overhead |
|---|---:|---:|---:|---:|
| Pure B | 4.96 / 4.49 ms | 3.26 / 3.97 ms | 840 B | 179% |
| NumPy | 128.41 / 707.86 ms | 114.26 / 121.01 ms | 30,689,609 B | 0.209% |
| Dynamic plugin | 58.87 / 331.50 ms | 47.82 / 53.99 ms | 11,997,484 B | 0.014% |

The two hosted workloads missed their first-start budgets. The tiny pure archive missed its format-size budget. Every observed memory comparison and the plugin's post-start computation met budget. Running two different hosted packages concurrently in a fresh cache also exposed a race in publishing the shared Python library. Separate cache files still held identical contents on two disk inodes.

## Integrated replay

Both profiles were built and measured sequentially at the [same source revision](https://github.com/Jtensetti/B/commit/0db508a14da9e881b3f6802e06b8e41e149c200d). Each series used freshly sealed and relocated archives, a freshly built host engine and an ARM64 engine from that checkout. Its original local commit was `b561cf8acc0e4e6b5236c633801302fcf264a87c`. Values in paired columns are direct / packaged medians of five observations. All profile results are retained. [Default compact measurements](results-compact.json) · [Fast-start measurements](results-fast-start.json)

| Profile | Case | First start (ms) | Warm start (ms) | Peak RAM on first start (MiB) | Package size | Format overhead |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| compact | Pure B | 3.5 / 3.2 | 4.3 / 3.0 | 4.5 / 4.6 | 337 B | 11.96% |
| compact | NumPy | 123.5 / 274.2 | 113.1 / 128.7 | 99.1 / 99.1 | 30,743,133 B | 0.21% |
| compact | Dynamic plugin | 46.7 / 164.7 | 48.2 / 56.4 | 20.5 / 20.5 | 12,008,488 B | 0.02% |
| fast-start | Pure B | 4.7 / 5.3 | 4.2 / 4.9 | 4.5 / 4.5 | 337 B | 11.96% |
| fast-start | NumPy | 130.3 / 181.9 | 120.0 / 132.0 | 99.1 / 99.1 | 83,755,191 B | 0.08% |
| fast-start | Dynamic plugin | 65.0 / 101.2 | 51.3 / 55.5 | 20.5 / 20.6 | 34,339,379 B | 0.005% |

| Profile | Plugin execution after ready, first (ms) | Plugin execution after ready, warm (ms) | Idle RSS after ready, warm (MiB) | Numeric budgets met |
| --- | ---: | ---: | ---: | ---: |
| compact | 2,096.0 / 2,058.6 | 2,032.8 / 2,171.8 | 20.5 / 20.5 | 14/19 |
| fast-start | 2,193.5 / 2,103.6 | 2,067.0 / 2,063.2 | 20.5 / 20.5 | 17/19 |

**compact** returned the expected output in 60/60 timed invocations, 3/3 clean offline launches and 2/2 simultaneous first launches. The cache reused one inode in both target views for 1/1 overlapping payloads. Allocated cache storage was 88.1 MiB together versus 119.1 MiB separately. NumPy missed both startup ceilings. The plugin missed its first-start ceiling and ran 6.8% slower in the warm post-start window. The tiny pure package exceeded the 5% size overhead limit.

**fast-start** returned the expected output in 60/60 timed invocations, 3/3 clean offline launches and 2/2 simultaneous first launches. The cache reused one inode in both target views for 1/1 overlapping payloads. Allocated cache storage was 88.1 MiB together versus 119.1 MiB separately. Warm NumPy startup exceeded the 130.0 ms ceiling by 2.0 ms. The tiny pure package exceeded the 5% size overhead limit.

Under ARM64 emulation, pure B produced 42 through both paths. The direct and packaged single-launch times were 132.6 and 133.9 ms in the compact series, and 145.7 and 140.4 ms in the fast-start series. Both x86-64 hosted packages rejected the unsupported target before starting. Emulation is a portability check with one observation per path.

Format overhead counts framing, manifest and index bytes over the stored or compressed blob payload. Fast-start retains large native binaries without compression, so it increases total file bytes. Both the ratio and the total size are shown. For the tiny pure program the fixed 36-byte prefix and digest alone exceed the allowed 5%.

The harness reports peak sampled process-tree RSS on every run and normal RSS while the interactive plugin waits for input. Its post-start result uses the same eight 5,000,000-element sums in each mode. These runs do not establish a steady-state percentage for every library or a general cross-platform performance guarantee.

The compact timing collector had already persisted all timed observations and the independent offline checks when its inode audit counted two verification metadata files as directories. The corrected audit enumerates only directories. The two concurrent functional launches were repeated with a fresh cache, and the original timed observations were kept. The runtime trees for local `b561cf8` and public `0db508a` are identical (`2b4e70886a4b7584c6cb14f2de24c994de9fffab`).

## Reproduce

On Linux x86-64, use a Python 3.12 environment with NumPy and the optional package builder installed. Place the Go compiler, `unshare`, `mount`, and `chroot` on PATH. The clean-filesystem check needs unprivileged user, mount, PID and network namespaces enabled. The parent of the study directory and of the JSON output must exist. The study directory itself must be new.

```sh
python -m pip install '.[bpack]' numpy==2.3.5
(cd b_lang/nativevm && CGO_ENABLED=0 go build -trimpath -o /tmp/bvm .)
(cd b_lang/nativevm && CGO_ENABLED=0 GOARCH=arm64 go build -trimpath -o /tmp/bvm-arm64 .)
python experiments/bpack/measure.py --engine /tmp/bvm --out /tmp/series1.json \
  --workspace /tmp/bpack-study --emulator /usr/bin/qemu-aarch64 --emulated-engine /tmp/bvm-arm64
```

Run a second time with a new study directory, output file and `--storage fast-start` to collect the other policy. A completed run writes the individual observations even when a budget fails. A nonzero exit indicates an unmet claim or failed invocation. Supplying `--packages DIR` instead reuses an existing build of all three packages. Absolute times vary by machine, build and filesystem. The registered comparison uses the preselected five pairs per mode and includes abnormal observations.
