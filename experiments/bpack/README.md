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

## Reproduce

On Linux x86-64, use a Python 3.12 environment with NumPy and the optional package builder installed. Place the Go compiler, `unshare`, `mount`, and `chroot` on PATH. The clean-filesystem check needs unprivileged user, mount, PID and network namespaces enabled. The parent of the study directory and of the JSON output must exist. The study directory itself must be new.

```sh
python -m pip install '.[bpack]' numpy==2.3.5
(cd b_lang/nativevm && CGO_ENABLED=0 go build -trimpath -o /tmp/bvm .)
(cd b_lang/nativevm && CGO_ENABLED=0 GOARCH=arm64 go build -trimpath -o /tmp/bvm-arm64 .)
python experiments/bpack/measure.py --engine /tmp/bvm --out /tmp/series1.json \
  --workspace /tmp/bpack-study --emulator /usr/bin/qemu-aarch64 --emulated-engine /tmp/bvm-arm64
```

A completed run writes the individual observations even when a budget fails. A nonzero exit indicates an unmet claim or failed invocation. Supplying `--packages DIR` instead reuses an existing build of all three packages. Absolute times vary by machine, build and filesystem. The registered comparison uses the preselected five pairs per mode and includes abnormal observations.
