# Go results and the cost of a sealed program

These measurements concern the hosted 0.39 Preview compiler. The native
Bee CLI alone cannot compile this program. The sealed result needs a
compatible BVM and OS. It embeds Python and Go workers. The original source
tree, Go SDK and separately installed Python are absent from the recipient's
search path.

## What was measured

On Darwin arm64, Go 1.27.4 with cgo disabled listed 379 standard packages.
The audit excludes cmd, vendor, internal, builtin and unsafe. Of 178 packages
inspected, the adapter recognized 558 single-value functions, 50 additional
multiple-value functions and 175 explicit forms that return modified arguments.
Only 22 of those 175 forms belong to functions without ordinary value results.
Adding 175 to the number of functions would double-count 153.

Forty-one affected packages were built individually. The three strict
straight-line programs exercise all 50 newly recognized multiple-value
functions in 19 packages. They check 51 JSON results, including the error
path of net.SplitHostPort. This does not test all possible inputs, the 558
single-value functions or all 175 output forms. In particular, the regular
ascii85.Decode call checks only the two counts. Separation of the actual
output buffer, unchanged Bee input, error precedence, mutable maps and
pointers is tested separately in tests/test_go_outputs_preview.py.

The first rebuild after a storage interruption failed to link net. A fresh
local Go build cache passed all 41 builds. Never treat a missing package or
unsupported Go version as a passing case. The exact fixtures depend on Unix
and Go 1.27 APIs such as CutLast. CI exercises a smaller compatible set on
Go 1.24.

## Two packages of the same program

The baseline is b621af45f49b2c32ffb278e7fa2611047986e5af, the first revision
that could run these 51 calls. Both sides use the same source, ordinary
fast-start storage, the same BVM and all 51 expected values. The new build
selects reachable methods, strips debug information and groups stateless
standard packages. It also checks the active toolchain when loading metadata
and sealing the program. Other packaging changes are included, so the
experiment cannot attribute time saved to one individual change.

| Darwin arm64, 12 pairs per cache condition | Baseline | Updated |
| --- | ---: | ---: |
| Hive archive, bytes | 102,888,138 | 40,295,199 |
| Native worker files and their manifest, bytes | 81,475,399 | 22,160,260 |
| Median execution with a fresh Hive cache, ms | 804.58 | 423.98 |
| Median execution reusing the Hive cache, ms | 561.53 | 313.07 |

The archive excludes the common BVM executable. Each launch verifies the
archive hash and runs the whole program. Both archives run under a relocated
path with a fresh home per pair, an empty PATH and a controlled environment
variable. Warm runs reuse that home once. Order alternates each pair.
OS caches, machine load and concurrent development jobs were uncontrolled.
The new archive was faster in 12 of 12 fresh-cache pairs and 10 of 12
warm-cache pairs. Two warm runs took 2.71 s and 1.46 s. All 48 launches
matched the expected answers. This is a local paired observation, with no
claim about other languages, hardware, cloud costs or tail latency.

## Reproduce

Use the repository's Python dependencies including the bpack extra. Supply
a compatible BVM path in BVM and run the commands from the repository root.
Use fresh report paths. The detailed timing report records the engine,
archive and fixture hashes and all samples. The script runs both archives
as native code, so use trusted builds.

```sh
python -I -B experiments/toolchain/go_results.py --out inventory.json --probe
git worktree add --detach ../bee-before-go-sharing b621af45f49b2c32ffb278e7fa2611047986e5af
python -I -B experiments/toolchain/go_hive_size.py build --root ../bee-before-go-sharing --archive before.hive
python -I -B experiments/toolchain/go_hive_size.py build --archive after.hive --out build.json
python -I -B experiments/toolchain/go_hive_size.py compare --engine "$BVM" --baseline before.hive --archive after.hive --pairs 12 --out replay.json
```

A separate toolchain check used one process and one Bee cache. Switching
Go 1.27.4 → 1.24.12 → 1.27.4 → 1.24.12 previously leaked CutLast across
versions. After the fix only the two 1.27.4 reads exposed it. Both versions
still ran Cut, with separate live workers and distinct sealed digests.

To check the switch with real SDKs in the same process, point NEW and OLD
at the directories containing their go executables. The test only uses a
temporary Bee cache. It expects Go 1.27.x and 1.24.x.

```sh
python -I -B experiments/toolchain/go_cache_switch.py --new-bin "$NEW" --old-bin "$OLD"
```
