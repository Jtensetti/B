# What happened to the 329 jointly rejected files?

The [Preview comparison](COVERAGE.md) starts with 432 paths. Its production
compiler accepted 103 as standalone Preview programs. Both compilers
rejected the other 329. Rechecking those same 329 paths under the workflows
below produced **117 additional build artifacts** using the production
engine and hosted compiler. The self-hosted Bee compiler receives no extra
credit from this experiment. Its Preview comparison stays separate.

| Workflow or role | Paths | Outcome |
| --- | ---: | --- |
| Hosted web applications | 80 | All emitted HTML under the current strict web CLI |
| First-try study, A and B | 17 | All emitted validated 0.37 Combs |
| Pure package workloads, series 2–8 | 7 | All emitted 0.37 Combs and verified standalone BPack archives |
| First-try study, D adapters | 6 | All linked against the task's exact upstream Bee definitions in 0.37 |
| Historical native fixtures | 4 | All built using the editions below |
| Sunday revision fragments | 2 | Both generated Python when supplied to their respective booking programs through `--with` |
| Queen’s Hive page | 1 | Built a 0.38 Comb and verified the sealed Hive |
| Explicit foreign dependencies | 198 | Build untested. Requires a separate host or discovery workflow |
| Native provider clients | 7 | Build untested. Three SQLite clients and four native benchmark clients |
| SQLite consumer examples | 3 | Unexecuted provider contracts |
| Web modules | 3 | Nordic model and theme, plus the Pollen theme. Counted only as components |
| Pollen gallery | 1 | Pinned 0.38 hosted route unresolved. A live-backend probe rejected `hex_color` with `E_NAME` |
| **Total** | **329** | **117 built, 208 unprobed, 3 components, 1 unresolved application** |

A build counts once per original path, including the two separate revision
fragments. Extra products and repeated edition probes do not increase that
count. A successful build establishes no runtime, browser, performance or
long-term support result.

The [foreign source follow-up](foreign-workflows.md) records separate
checks for the 208 inputs left unprobed in this table.

## How workflows were selected

- The [web study harness](../web-lifecycle-study/harness.py) and
  [first-try harness](../first-try-100/harness.py) specify strict web builds.
  The 80 applications include 54 lifecycle snapshots, 25 first-try C
  submissions and Nordic Cloud Studio. The current CLI wrote a standalone
  HTML document containing a script for each. No browser rendered it.
  The older study's original tool version was not replayed.
- The [standalone engine](../../b_lang/nativevm/build.go) defaults unmarked
  sources to 0.37. The [package builder](../../b_lang/bpack.py) selects
  0.37 for unmarked workloads. The experiment built those pure archives
  directly with the standalone engine, avoiding the archived host packager.
  It checked every emitted Comb with `bvm check` and every archive with a
  SHA-256 pin and `bvm verify`.
- D05 and D21–D25 require a private upstream library. The driver takes
  only the six literal Bee definitions from the pinned
  [task data](../first-try-100/tasks.py) and links through
  `--library upstream=...` as in [compile_adapter_bir](../../b_lang/immortal.py).
  The study harness and linked programs were never executed.
- [Native engine tests](../../tests/test_native_engine.py) identify
  `scale.bee` as a 0.20.1 unit fixture and exercise `program.bee` through
  the unmarked historical distribution path, probed here with 0.33.
  The [compatibility example](../../docs/compatibility.md) links the
  0.20.1 client to a 0.33 tariff library. The link was checked without
  evaluating consumer examples.
- Two fixtures deliberately preserve edition differences. The
  [constructor test](../../tests/test_record_constructor_preview.py)
  expects Preview to reject the omitted optional field with `E_ARITY`.
  Its 0.38 native build succeeds. The unit test expects `scale.bee` to
  fail in 0.33 with `E_UNIT`. These are regression tests for distinct rules.
- The [revision](../../docs/executable-changes.md) and
  [question](../../docs/precedent-questions.md) examples supply `sunday.bee`
  alongside `booking.bee`. The driver builds each pair and parses the
  generated Python as syntax only. It never asks the runtime for an answer.
- Queen’s Hive explicitly selects 0.38. The original page and layout
  files were kept together. Preview rejects the page for a name conflict.
  Its 0.38 Hive is 10,538 bytes with the measured engine. This observation
  covers only the page module and its imports.
- The [Pollen gallery](../../design/pollen/README.md) also declares 0.38.
  This study does not execute archived Python readers. Its separate
  current-backend probe cannot determine the result of the pinned build.

## Migration priorities

The standalone engine probed all 37 pre-Preview entries in the frozen
source profile table for the 29 pure native clients and fixtures, a total
of 1,073 builds attempted. Both 0.33 and 0.37 accepted the same 27.
Only the optional-field fixture and Queen’s page compiled in 0.38.
Of its 27 rejections, 26 gave a specific first vocabulary change and one
was the unit fixture. All seven pure package sources first hit
`read_line` → `next_line`. The report retains the compiler's first rename
for each file. A migration tool should respect lexical scope and rerun
type checks after each change. These measurements do not show that a
single substitution would finish a migration.

The largest untested population is foreign-dependent. Of 198 files with
`use` or `adopt`, 170 reference Python, 80 JavaScript, 62 Go, 39 .NET,
24 C#, 24 Rust project imports and 19 Rust host imports. Categories
overlap. These counts describe source declarations. No provider has
been qualified or shown to be missing on the machine. Preserve each
provider's original fixture and contract in a separate isolated study.

## Reproduce

Use the trusted project compiler and an existing Python environment
with the project's Lark dependency, a full clone of Bee and the pinned
Queen’s Hive checkout described in [COVERAGE.md](COVERAGE.md).

```sh
python3 -I -B experiments/toolchain/cross_workflows.py \
  --engine "$(command -v bvm)" --queens ../queens-hive \
  --out cross-workflows.json
```

The report records a row per jointly rejected path, its two Preview
outcomes, role, applicable edition trials and output digests. The driver
checks the entire frozen inventory, uses isolated working directories and
empty child process search paths, and never modifies a source file. It
runs only trusted build tools. It skips foreign declarations and native
provider cases and blocks process launches, sockets, archived edition
readers and execution of generated Bee code in the hosted worker.
These controls cannot sandbox an untrusted compiler.

The 13 December 2026 run on macOS ARM64 used Python 3.14.6 and Lark 1.3.1.
Two runs took 22.0 and 21.4 seconds. They produced byte-identical reports
with no process, validation or timeout errors.
The compact checkpoint came from `6af84a0`. The corpus, task literals
and compiler identities are recorded in the generated report.

| Input | SHA-256 |
| --- | --- |
| Preview checkpoint | `555085000e573b385a2fa5acd8d896d7217fe5a34ffb83577423b8fc60cb9c4e` |
| Production engine | `db5023a1a94a57f23f26606207fc7f7f67b0a5a201d6005bac12028491d09c58` |
| Hosted compiler files | `2e4141b09bcb1fdf4d4c6e69bfc6d6edd994574cbd35a9258e5ca98ac8d711bf` |
| Full JSON report | `0fe76a1f3b59db823e67e41561fe23ed9809df0bb4dabc94afe264df13e969d6` |
