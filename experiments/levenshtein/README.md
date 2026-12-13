# Levenshtein process benchmark

**[Results on main](results/main-ee3119e0/README.md)** · [Earlier branch measurements](results/README.md)

This experiment reruns the Bee comparison against
[Christian Scott's benchmark at 8d94524](https://github.com/christianscott/levenshtein-distance-benchmarks/tree/8d94524792ac2f5fd6cc6eed0a78160c7e2de815).
It preserves the Bee files from the original measurement on Bee 1d9174f.
The comparison covers these programs on the pinned ASCII workload. It does
not measure general language performance or Unicode equivalence.

## Reproduce

On Linux, use Git, GNU patch, Python 3, Node, Go, rustc and Cargo. The original
run used Python 3.12.16, Node 24.24.0, Go 1.25.14 and Rust/Cargo 1.100.1.
Start in the Bee repository root with a fresh build directory.

```sh
exp=experiments/levenshtein
mkdir -p "$exp/build"
git clone https://github.com/christianscott/levenshtein-distance-benchmarks.git "$exp/build/upstream"
python3 "$exp/run.py" prepare "$exp/build/upstream"
(cd b_lang/nativevm && CGO_ENABLED=0 GOTOOLCHAIN=local go build -mod=vendor -buildvcs=false -trimpath -o ../../experiments/levenshtein/build/bvm .)
python3 "$exp/run.py" check --bvm "$exp/build/bvm"
python3 "$exp/differential.py" "$exp/build/bvm"
python3 "$exp/run.py" python
python3 "$exp/run.py" compare --bvm "$exp/build/bvm"
```

Preparation reads Git objects directly at the pinned commit, applies
`checksum.patch` to a separate copy and builds the references. For another
Bee build, reuse the prepared references. Each invocation prints a new output
directory. Use `--output PATH` to choose a fresh directory and `--cpu N` to
choose a logical CPU for a measurement. Keep the CPU the same throughout.
The original slow engine can take over 20 minutes per full run.

## Work and checks

* Each process splits the input once into 1,112 entries, including the final empty
  string. Each pass
  compares an initially empty string to the first entry and then all adjacent
  pairs. The full loop has 10,000 passes and 11,120,000 calls, corresponding
  to 576,000,000 cells in the dynamic programming recurrence.
* `check.bee` and the reference programs must match all 1,111 adjacent
  distances in `expected.txt`. They sum to 2,950. Including the initial
  comparison adds two. Each timed process prints the checksum 29,520,000.
  Any mismatch aborts the run. `differential.py` adds independent checks
  outside the timer.
* The patch leaves the distance functions intact. It makes the sum observable,
  controls pass count and skips vector output during timing. It also adds
  vector output for Python and updates its internal timer. The instrumented
  entry points and the two Bee sources are checked against SHA-256 values
  from the first experiment. The C program is excluded because it can pass
  a null pointer to strlen, reads uninitialized memory and has space for
  fewer lines than the input.

## Timing

The driver pins itself and its children to one allowed logical CPU, sets
`GOMAXPROCS=1` for each child and runs processes sequentially. Wall time
from Python's monotonic clock includes process startup, input preparation,
all passes and checksum output. Compilation is excluded. Bee receives the
sample on stdin. Rust embeds it at build time. The other implementations
read a file. Internally reported times use different timer boundaries and
are retained as raw output only.

The comparison uses a full unscored warm-up per language, followed by five
blocks with fresh Bee, Rust, Go and JavaScript processes in seeded shuffled
order. Use the median of those five observations. Python has a separate
single full run due to cost. Each run writes the schedule and hashes to
`protocol.json`, observations to `runs.jsonl` and checked results to
`summary.json`. CPU affinity does not isolate a VM from other work.

## What the engine optimizes

The 0.39-preview engine recognizes a bounded family of pure nested scans in
BIR. It verifies the driver, row tail call, cons builder, loop indices, initial
row, edge values and guards. It derives the score from the actual expressions
for both outcomes of a symbol comparison. A cell can take a minimum or maximum
over a subset of its left, upper and diagonal neighbours with signed integer
offsets and an optional constant. Scalar execution uses one private rolling
row. Direct calls such as those in the vector check also use this path.

For an exact integer sum of independent indexed pairs, the engine can group
equal grid sizes and pack input symbols once per immutable input. The grouping
contains every occurrence, even if a pair appears more than once. Each call
reinitializes its scratch row and computes all active cell scores. There is no
result memoization or loop-invariant sum multiplication. The engine does not
inspect benchmark filenames, names of user functions or expected values.

When all candidates fit a byte, the amd64 build uses baseline SSE2 for 16
independent grids at once. The portable implementation can use eight lanes
per 64-bit word for seven-bit scores. Wider and signed cases use scalar
arithmetic. Unsupported forms and unproved bounds fall back to ordinary Bee
evaluation, including arbitrary-precision integers. The optimizer skips
contracts, linked functions, legacy parameter rules and metered execution.
See the [planner](../../b_lang/nativevm/row_scan.go), [algebra](../../b_lang/nativevm/row_formula.go)
and [execution](../../b_lang/nativevm/row_execute.go).

## Independent checks

Run `python3 experiments/levenshtein/audit.py` after preparation. In two
separate untimed builds a Go source overlay records each returned group,
its grid dimensions, active lane count and every active result. Python
reconstructs the expected groups from the original sample and answer file
and requires byte-for-byte equality over **all** passes. The cell count
is inferred from the verified dimensions and active lanes. It excludes
padding. The differential tests also cover weighted edit costs, common
subsequences, local alignment at the final cell, changed names, integer
boundaries and contract failures. The Go tests compare plans with the
ordinary metered interpreter and use a separate full-matrix oracle for SIMD.

To reproduce the upstream shell protocol, create a sibling directory
`bee/` next to the upstream `go/` directory and copy `bench.sh`,
`bench-10000.bee` and `check.bee` into it. Set `BVM` to an absolute
engine path. Run `bash bench.sh` from each directory or use upstream's
runner. Modern Go may require `GO111MODULE=off` for the upstream program.
This separate check includes process startup in Bee's elapsed time and
uses the original internal timers for Go and Rust.
