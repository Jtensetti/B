# Large UTF-8 input to the Rust host

The [frozen protocol](PROTOCOL.md) exercises the real Rust standard-library
`str::replace` through an existing B import and a direct Rust executable. The
input is 6,553,601 bytes long, including its line terminator. It requires the
callers to replace 262,144 matches and preserve the same number of visually
similar, differently encoded sequences.

| Compiler and caller | Correct runs within budget | Maximum elapsed time | Maximum sampled process-tree RSS |
|---|---:|---:|---:|
| [Baseline B](results.json), `2711d74` | 0/3 | All stopped at 12 s | 109.9 MiB |
| Baseline direct Rust | 3/3 | 0.032 s | 12.2 MiB |
| [Fixed B](results-fixed.json), `9c5f398` | 3/3 | 0.461 s | 123.2 MiB |
| Fixed direct Rust | 3/3 | 0.032 s | 11.4 MiB |

The Rust host was checking the UTF-8 validity of the entire remaining request
for every ordinary character it decoded. The fix scans each uninterrupted run
of bytes up to a quote or escape, validates that span once and appends it. The
escaping rules and the chosen library operation stay the same. A Rust unit
test exercises long mixed Unicode spans adjacent to escapes and a surrogate pair.
The benchmark compares complete output bytes and records their SHA-256 digest.
All runs used rustc 1.100.1 on Linux x86-64.

Two additional development collections are archived. The [first verification
of the patch](results-patched-check.json) ran on the baseline tree with the
single fixed host source file (SHA-256
`70d3c4372d17646e0540eb85aa53aaebf363504aea66937325d0b27bb7ff9fb5`)
and passed all six invocations. An attempted worktree switch before the new
commit was visible locally produced a [second baseline run](results-baseline-repeat.json);
all three B invocations timed out again. The fixed result in the table comes
from a fresh detached checkout of the published repair.

From a checkout with B installed and a working Rust toolchain, run
`python experiments/large-library-workloads/hosts/rust/collect.py --out /tmp/rust-host.json`.
The runner builds and warms both paths before collecting. The 12-second and
512-MiB limits, data, expected output and order are identical at both revisions.
This tests large data across one Rust standard-library API. Other crates and
platforms require their own measurements.
