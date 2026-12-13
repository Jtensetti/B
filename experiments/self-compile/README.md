# Rebuilding the compiler with Bee

[Compiler and language subset](../../bootstrap/README.md) · [Original gates](GOAL.md) · [Registered programs](cases.json) · [Additional cases](regressions.json)

The original Go front end and three generations of the Bee front end
produced **the same 196,309 bytes** for [compiler.bee](../../bootstrap/compiler.bee)
at revision `14dfdf5`. The output SHA-256 was
`df57a39e4733c4e9556a5f347bd7ae8730fc201c495136331c6c55ecf1f219f4`.
This shows a fixed point on the tested program. Both paths share the
same virtual machine and the same BIR format.

## Reproduce

From the repository root with Python 3.9+ for the test driver and Go for
the initial tool build, use a fresh output directory.

```sh
mkdir -p build
(cd b_lang/nativevm && CGO_ENABLED=0 go build -trimpath -ldflags '-s -w' -o ../../build/bvm .)
(cd b_lang/nativevm && CGO_ENABLED=0 go build -trimpath -tags bee_pure_runner -ldflags '-s -w' -o ../../build/bvm-pure .)
python3 -I experiments/self-compile/verify.py --engine build/bvm --runner build/bvm-pure \
  --out build/self-compile.json --save-hive build/compiler.hive
```

The runner option exercises exact executable recovery. The Hive output
is optional and must be new. It is the same payload the driver ran. In
the native workflow the `permanence-<platform>` artifact contains
`self-compile.json` and `compiler.hive`. Use the corresponding `bvm` to
run it. The [timing comparison](TIMING.md) also requires both historical
commits in a full Git checkout.

```sh
python3 -I experiments/self-compile/measure.py --engine build/bvm
```

## Evidence

| Check | Apple Silicon outcome |
| --- | --- |
| [First attempt](results/first-arm64.json) at `504209d` | All 32 frozen cases passed. G1, G2, G3 and the Hive build agreed. The seed used a different field order and JSON encoding. |
| [Stronger checks](results/verified-arm64.json) at `14dfdf5` | Seed, G1, G2, G3, Hive and the recovered executable all emitted identical compiler bytes. |
| Behavior change | Replacing the diagnostic literal `E_NAME` with `E_UNKNOWN` produced a different working compiler that returned the new diagnostic. The previous compiler retained its behavior. |
| Frozen programs | All 16 positive cases matched expected stdout and original Comb. All 16 negative cases produced their registered error and a source line without a program. |
| Follow-up cases | 15/15 passed. These were selected during development. |
| [Expression generator written in Bee](generate.bee) | Eight ordered left operands × eight right operands × 16 forms gave 1,024 distinct print statements. Both compilers agreed on generator bytes and all eight batches. Each ran with matching stdout. |

The initial test suite missed a change in record evaluation order,
conditionals on the right of a binary operator, some comprehension name
collisions and constant assertion handling. The corrected compiler sorts
named field operands, parses nested branches, checks binder scope and
evaluates known integer and Boolean facts without running user functions.
The [bounded language contract](../../bootstrap/README.md) lists remaining
differences, including the extent of static assertion checking.

The [six native jobs](https://github.com/Jtensetti/B/actions/runs/49122159882)
at `c851c1b` passed the self-compilation step, including 32 frozen cases,
10 follow-up cases and executable restoration, on Linux, macOS and Windows
with both x86-64 and ARM64. That revision precedes the expression generator
and additional assertion checks. Check the workflow on the revision being
deployed for its own results.

## Size and latency

The local build used Go 1.27.4, darwin/arm64, CGO disabled and stripped
symbols. The portable Hive occupies **14,378 bytes**. The pure runner
occupies 3,793,122 bytes. The standalone compiler occupies 3,989,479 bytes
and its compressed executable snapshot occupies 1,706,851 bytes. The full
`bvm` used for verification occupies 5,633,970 bytes. A portable Hive needs
a compatible engine. The executable snapshot retains this specific engine
and still needs a compatible host.

| Compiler on the same source | Median elapsed time |
| --- | ---: |
| Go front end in bvm | 10.25 ms |
| Bee before avoiding unnecessary operand and symbol work | 142.13 ms |
| Bee after that change | 112.35 ms |

[All 45 measured launches](results/timing-arm64.json) and nine warmups
returned identical bytes. Median latency fell 21% for this Bee rebuild.
The Go front end was still about 11 times as fast. This experiment measured
neither general program speed nor the cost of an AI writing or maintaining
a program. Freezing a compiler also preserves its defects. Keep the original
for reproducibility and validate replacements separately.
