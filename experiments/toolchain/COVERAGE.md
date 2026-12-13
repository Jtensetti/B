# What can the Bee compiler build?

The [frozen inventory](corpus.json) covers all 429 tracked `.bee` files
in Bee at `7aed498` and all three in Queen’s Hive at `2b7cb64`. It includes
four project manifests. There are 429 distinct source contents across
432 paths. Each path is a separate build, including repeated sources,
libraries, negative fixtures, historical examples, web programs and hosted
applications. Each file retains its name, contents and relative imports.

## Latest local comparison

On macOS ARM64, the updated Bee compiler reproduced **103 of 103**
successful reference builds and **103 of 432** input paths overall.
The remaining 329 paths were rejected by both compilers. Neither side
produced a unique acceptance, differing Comb, crash or timeout. Edition
selection still matters. The [cross-workflow report](cross-workflows.md)
accounts separately for 117 products built using other routes.

The [checked-in outcomes](checkpoint.json) preserve each path, result and
hash or error code. Run with both `--against` and `--require-parity`.
The original four matches, the intermediate 67 and 99 matches and the
latest 103 all use the same input inventory. Developers saw these programs
while extending the compiler. This is a regression suite, not a held-out
language or AI-author benchmark. A byte match also cannot detect a shared
bug in the VM.

## Starting measurement

On macOS ARM64, the original self-hosted compiler from `7aed498` matched
**4 of 103** successful standalone Preview builds, or **4 of 432** inputs
overall. A second run with explicit wire validation gave the same results.

| Source set | Paths | Reference builds | Byte matches | Reference only | Candidate only | Different Comb | Both rejected | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bee | 429 | 101 | 4 | 97 | 0 | 0 | 328 | 0 |
| Queen’s Hive | 3 | 2 | 0 | 2 | 0 | 0 | 1 | 0 |
| All | 432 | 103 | 4 | 99 | 0 | 0 | 329 | 0 |

The four matches were the compiler, the quote example, the expression
generator and `first-try-100/submissions/b/A15/solution.bee`. Of the 99
other programs that the production front end accepted, 67 failed with
`E_TYPE` and 32 with `E_SYNTAX` in the Bee implementation. The reference
rejected 201 inputs with `E_SOURCE`, 83 with `E_BACKEND`, 41 with `E_NAME`,
two with `E_ALSO`, one with `E_ARITY` and one with `E_UNIT`.

This measures one compilation mode. The comparison explicitly selects
`0.39-preview` and `--target comb` for both front ends. Some files target
other editions or backends. For example, the real Queen’s Hive application
uses 0.38. The reference built its commands and layout modules in Preview
but rejected its page module for name shadowing. A shared rejection cannot
establish compatibility. No generated application is run in this study.

## Reproduce from a full checkout

The script reads committed Git trees, independent of local edits. Both
repositories must have the pinned commits available. For CI, use a full
history checkout of Bee and a checkout of `Jtensetti/queens-hive` at
`2b7cb64b4603a4f0af6c0b389a828137b15c3141`. Set `--queens` to that checkout.
No network or third-party Python packages are needed by the driver.
The following commands assume a trusted production `bvm` on PATH and
the current standalone compiler at `build/bee`. The latter can be
created with the separate integration test below.

```sh
mkdir -p build
git show 7aed49819036e6d0d9610c4ad2da1b7b01f24e8f:bootstrap/compiler.bee > build/original.bee
bvm build build/original.bee --edition 0.39-preview --target hive -o build/original.hive
python3 -I experiments/toolchain/coverage.py --engine "$(command -v bvm)" \
  --compiler build/original.hive --queens ../queens-hive --out build/baseline.json
python3 -I experiments/toolchain/coverage.py --engine "$(command -v bvm)" \
  --bee-engine build/bee --queens ../queens-hive --out build/current.json \
  --against build/baseline.json
```

Use a new report path on each run. The two candidate modes are distinct.

* `--compiler` feeds the original source bytes to a trusted compiler Hive
  through stdin. This interface cannot resolve file imports by itself.
* `--bee-engine` invokes the candidate’s `build --frontend bee` command
  on the same extracted project as the reference. This tests the combined
  driver and compiler. A successful build alone cannot establish that the
  driver has no fallback. Verify that property separately.
* `--bee-only` permits an explicitly partial inventory for CI without a
  Queen’s Hive checkout. Compare it only to another Bee-only report.

The driver checks the inventory hash, tree identities, source membership
and file bytes before starting any compiler. It extracts just the pinned
files and manifests from `git archive` into an isolated temporary tree.
Each invocation gets an empty PATH, private cache, new output path and
ten seconds. The production engine runs `check` on each emitted Comb.
Use trusted binaries and compiler Hives. These checks do not sandbox code.

Each row records separate results from both compilers. Accepted results
carry their exact byte count and SHA-256. A mismatch includes the first
differing byte offset. Diagnostic rejections, malformed output, timeouts,
process failures and crashes remain distinct in the report.

## Gate regressions in CI

Use `--baseline-out build/baseline-compact.json` on a reviewed run to
produce a smaller baseline alongside the full report. Each path maps to
two values, reference first and candidate second. A SHA-256 means the
compiler emitted a validated Comb. An error code records a rejection.
Store the reviewed file separately from fresh reports. CI should pass it
to `--against` on every platform and keep the full `--out` as an artifact.
Use the same pinned commits across platforms. Executable digests may vary.
Missing or duplicate sources and different scopes invalidate the comparison.

| Exit | Meaning |
| --- | --- |
| 0 | Report completed and every requested gate passed. Existing gaps can remain. |
| 1 | At least one process, validation or protocol failure, or an invalid input. |
| 2 | With `--against`, an exact match was lost, a reference result changed, or a new candidate-only or differing build appeared. |
| 3 | With `--require-parity`, some builds still differ in acceptance or emitted bytes. |

Reference changes include different rejection codes. A lost match cannot
be offset by gains elsewhere. The strict check measures build parity only.
Two rejections need not express the same diagnostic. File counts cannot
establish how much of the language is implemented or the quality of
generated applications.

## Verify the standalone compiler

Use the current branch's `bvm` with the `toolchain` command, a matching
runner built with the `bee_toolchain_v2` Go build tag, and trusted compiler
source. On Windows append `.exe` to executable filenames.

```sh
mkdir -p build
bvm build bootstrap/compiler.bee --edition 0.39-preview --target hive -o build/current.hive
python3 -I experiments/toolchain/verify.py --engine "$(command -v bvm)" \
  --runner build/bee-runner --compiler build/current.hive --out build
python3 -I experiments/toolchain/modules.py --engine "$(command -v bvm)" --bee build/bee
```

This integration test executes trusted programs. It provisions the
compiler from pinned inputs, rebuilds twice, recovers the third generation
as an executable snapshot, and restores it. All four executables must be
byte-identical and build the same Comb, Hive and native quote application.
The test checks output on fixed input, bad pins and protected destinations.
It changes a compiler diagnostic, checks that the change takes effect and
verifies that an invalid compiler stops builds, checks and source runs.
On success it writes `bee` and `toolchain.json` into an existing directory.
Neither output may already exist. These controls demonstrate the tested
code paths. A separate inspection of the binary is required to establish
whether any seed parser symbols remain.

The separate module suite compares v2 local imports and v3 linked libraries
with the current seed, checks diagnostics and output protection on both
tools, deletes the source tree and runs the sealed Hive files again.
