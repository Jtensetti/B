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

## The opt-in Go-only runner

The same frozen 51-answer workload also builds with `--go-native`. This
route preflights the program with a dedicated Bee VM, then bundles that
runner, BIR, a dispatch manifest and the exact selected Go workers. The
recipient does not need Python, PyInstaller or a Go SDK. The builder still
uses Python and Go. The common BVM that verifies and launches the Hive is
separate. In this experiment that executable was 5,683,986 bytes.

The first native build and a fresh rebuild of the same program in a
different directory were byte-identical on this machine. Their SHA-256
was `caddb2276ffb6c19cca0b87318764403b08525adc1f8c1ca82a251c2c7888c4c`.
This is one local replication. It does not assert identical archives across
different compilers, operating systems or programs.

| Same program on Darwin arm64 | First multiple-result build | Selected Python host | Native Go runner |
| --- | ---: | ---: | ---: |
| Archive bytes | 102,888,138 | 40,295,199 | 25,976,070 |
| Workers including manifest, bytes | 81,475,399 | 22,160,260 | 22,160,260 |

Each timing row below is a separate comparison. Background load changed
between runs. Use only the measurements paired within each row. A fresh
cache is a fresh BVM extraction directory. The OS may already have the
files in memory.

| Comparison, 12 pairs per condition | Before fresh / warm, ms | Native fresh / warm, ms |
| --- | ---: | ---: |
| Selected Python host vs native, same workers | 271.43 / 176.02 | 87.99 / 64.03 |
| First multiple-result build vs native | 391.42 / 278.52 | 73.35 / 46.32 |

Both comparisons used 48 launches each, and every launch matched all
51 expected JSON answers. The native archive finished first in all 24
pairs of each comparison. The first comparison isolates the runner change
more closely. Neither comparison measures general programming language
performance or development cost.

```sh
python -I -B experiments/toolchain/go_hive_size.py build --go-native --archive direct.hive --out direct-build.json
python -I -B experiments/toolchain/go_hive_size.py compare --engine "$BVM" --baseline after.hive --archive direct.hive --pairs 12 --out hosted-to-direct.json
python -I -B experiments/toolchain/go_hive_size.py compare --engine "$BVM" --baseline before.hive --archive direct.hive --pairs 12 --out first-to-direct.json
```

The two replay reports and the native build report are alongside the
fixtures. The ordinary and tagged Go test suites, a clean wheel installation
without PyInstaller, and both Go 1.24.12 and Go 1.27.4 were exercised on
Apple Silicon. See tests/test_go_native_preview.py for a migration check
that replays an approved hosted Hive before accepting a new native one,
then rejects an intentional change without replacing either delivery.

## Comparison with direct Go calls for missing and empty values

The [Bee client](collections.bee) and an [independent Go program](collections.go)
run the same batch. The Go program calls the packages directly and uses
no adapter code. The comparison preserves null, empty lists, numeric
types, record fields and boolean values. It includes all 259 byte strings
of length zero through three over 0, 32, 58, 165, 195 and 255. Each string
is paired with five separators and five split limits. Five URL tails
rotate through the requests. They are repeated, so the 6,475 requests
are not 6,475 distinct URL tests.

| Darwin arm64 | Direct Go results | Hosted matches | Relocated native Hive matches |
| --- | ---: | ---: | ---: |
| [Go 1.24.12](collections-go1.24.12-darwin-arm64.json) | 25,900 | 25,900 | 25,900 |
| [Go 1.27.4](collections-go1.27.4-darwin-arm64.json) | 25,900 | 25,900 | 25,900 |

Both Go versions gave identical canonical answers. There were 596 distinct
Cut results, 822 SplitN results, 181 TrimSpace results and 5 JoinPath
results. The original temporary project was removed before the replay
in a fresh home with an empty PATH. The test did not block networking
at the operating system level. It did not measure comparative speed.

The [updated inventory](collections-inventory-darwin-arm64.json) read 178
packages on Go 1.27.4 and built all 46 affected workers. It found 562
single-result and 50 multiple-result functions, 179 output-copy forms
and 94 nullable views. These views refer to existing functions. The
four recognized variadic signatures include a collision with the curated
two-argument path.Join. Its list form is available through outputs.Join.
The inventory counts discovery separately from execution. The original
51-answer fixture still passes and its contents are unchanged.

Run with the repository's Python dependencies, a compatible local Go SDK
and a trusted BVM. Use new paths for reports.

```sh
python -B experiments/toolchain/go_collections.py --engine "$BVM" --out collections.json
python -I -B experiments/toolchain/go_results.py --out inventory-new.json --probe
```

## Direct link comparison

The [initial run](pre-link-go1.27.4-darwin-arm64.json) at `a0c2b33`
found that a six-thousand-row program spent far more time running through
the Bee worker interface than through a direct Go program. At 6,475 rows
and 25,900 results, the fresh-cache medians were 781.51 ms for Bee and
31.39 ms for Go. Both the input and the results are pinned. The new
option links the selected Go functions into one dedicated VM. The
worker path also benefits from selecting only used methods when a
nullable call is present.

The [driver](../go_link_cost.py) compares three builds of the same
workload. Each SDK has its own series of 12 rounds. Every order of the
three programs occurs twice. Each program starts in a new process with
an empty PATH, first with a fresh home and then with the same home.
Only the Bee processes have a Hive extraction cache. System file caches
and other work on the machine were uncontrolled. Each sample covers
process startup, JSON input and output, and, for Bee, BVM launch,
archive validation and any extraction. Builds are excluded.

| Apple Silicon, median ms, fresh / reused home | Go executable | Bee workers | Bee linked |
| --- | ---: | ---: | ---: |
| [Go 1.24.12](link-go1.24.12-darwin-arm64.json) | 27.34 / 29.34 | 622.45 / 597.95 | 100.76 / 98.68 |
| [Go 1.27.4](link-go1.27.4-darwin-arm64.json) | 27.18 / 28.76 | 632.16 / 528.99 | 76.48 / 81.79 |

Both Bee versions emitted identical bytes. Each of the 144 launches
matched the fixed canonical answers. Go emitted 670,746 bytes of compact
JSON and Bee emitted 770,042 bytes with spaces. The linked version was
faster than workers in all 48 matched comparisons. Direct Go was faster
than linked Bee in all 48. Compare within each row. The original two-way
observation is included for context only.

| Build size, bytes | Go executable | Worker Hive | Linked Hive |
| --- | ---: | ---: | ---: |
| Go 1.24.12 | 2,097,298 | 7,317,901 | 3,299,147 |
| Go 1.27.4 | 2,686,226 | 8,966,045 | 3,838,554 |

**Both Hive columns require the separate 5,683,986-byte BVM used here.**
The linked program has no worker executable and runs trusted standard
library functions in the VM process. This reduces process isolation.
The interfaces differ in available functions. This study covers four
operations, including five distinct URL tails. It measures neither
service cost nor engineering effort.

```sh
python -B experiments/toolchain/go_link_cost.py --engine "$BVM" --out linked-results.json
```

### Check which methods link

The [build inventory](../go_link_inventory.py) generates a real Bee client
with one call site for every selected signature. It builds the Hive,
preflights the BIR and verifies that no worker executable was included.
The synthesized arguments are placeholders. **The client is never run.**
This checks the linking rules against the available SDK. It cannot
establish behavioral compatibility or completeness of the rules.

| Local SDK | Packages used | Distinct functions | Bee call sites including extra views |
| --- | ---: | ---: | ---: |
| [Go 1.24.12](bindings-go1.24.12-darwin-arm64.json) | 18 | 234 | 371 |
| [Go 1.27.4](bindings-go1.27.4-darwin-arm64.json) | 18 | 236 | 375 |

```sh
python -B experiments/toolchain/go_link_inventory.py --out link-inventory.json
```

### Rebuilding from the installed Python package

The first installed-package comparison at `4a71868` failed. On macOS ARM64
with Go 1.27.4, both builds had identical BIR and routes, but 119 bytes
differed in the runner. The Go build input hashes showed that the installed
wheel omitted `direct_zlib_loader.h`. Even with C interoperability disabled,
Go included this header in the package input hash for the checkout.

After including native VM headers in the wheel, the checkout and the
non-editable installation produced identical archives for both build
profiles on each of Go 1.24.12 and 1.27.4. All four SHA-256 values matched
the corresponding link comparison reports. The installed environment had
the wheel and Lark without PyInstaller. The Linux native-engine workflow
also compares both profiles explicitly. This is a within-SDK comparison.
Different Go versions produced different executables.
