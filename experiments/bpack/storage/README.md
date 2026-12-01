# Storage and first launch

On x86-64 Linux, storing large native images without compression reduced median first-launch latency for a Python plugin and a NumPy computation. The resulting packages were 2.86 and 2.72 times as large, respectively. B defaults to compact storage. An owner distributing over a fast local medium or provisioning many ephemeral execution environments can select `b build --target bpack --storage fast-start`.

| Workload | Compact bytes | Fast-start bytes | Compact median first launch | Fast-start median first launch |
|---|---:|---:|---:|---:|
| Dynamic Python plugin | 12,008,917 | 34,340,048 | 148.9 ms | 128.0 ms |
| NumPy on 4,194,304 integers | 30,741,593 | 83,754,799 | 239.4 ms | 191.5 ms |

Fast-start stores loadable ELF, PE and Mach-O files of at least 1 MiB. Both modes use the same hashes, executable bytes and application data. Compact archives can decompress independent blocks of large files in parallel. Each sample starts with a fresh application cache. Filesystem pages may already be in memory. All twelve invocations matched the workload oracle. The observed first-launch times varied considerably. NumPy compact samples ranged from 235.3 to 490.8 ms. The raw report includes every observation. [Policy comparison](results.json)

An earlier trial used ordinary serial DEFLATE streams and stored *all* ELF objects in its experimental variant. Dynamic startup medians were 267.6 and 181.3 ms, with 11,997,484 and 34,340,048 bytes. NumPy medians were 312.4 and 157.0 ms, with 30,689,609 and 86,649,500 bytes. All twelve results matched the oracle. The two trials use different reader builds and record engine hashes. Both were exploratory runs from development trees before the integrated performance study. [Original measurements](results-exploratory.json)

## Reproduction

Provide the hosted NumPy and dynamic plugin packages from the [main workload suite](../README.md). The driver reconstructs their exact staged files, verifies hashes and runs both storage modes on the same bytes. It times three pairs per workload, alternating the order, using the same measurement code as the main study. Application runtimes use one math thread and a PATH with no system programs. Only inputs from this trusted study should be used with its extraction helper.

```sh
python experiments/bpack/storage/compare.py --packages /path/to/study/packages \
  --bvm /path/to/bvm --out /tmp/compression-results.json
```

To repeat the exploratory all-ELF variant, pass `--exploratory` with the original ZIPs and the earlier engine. The baseline uses the original archive bytes.
