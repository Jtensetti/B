# Execution checks for the 103 standalone Preview builds

All 103 paths in the [frozen inventory](corpus.json) that the production
Preview compiler accepted were built again and executed. **40 paths have
historical expected results in this test.** They include 33 First Try
submissions with exact stdout matches and seven programs covered by
existing regression tests. All 63 historical cases passed.

The other 63 paths have no independent expected result in this study.
The new probes below check selected behavior. A program can agree with
both engines and still be incorrect.

## Results by source of evidence

| Evidence | Paths | Direct runs | What passed |
| --- | ---: | ---: | --- |
| First Try A/B | 33 | 33 | Exact published stdout for 9 A and 24 B submissions |
| Existing regression tests | 7 | 30 | 12 successful outputs and 18 expected rejections |
| Newly authored application cases | 17 | 22 | 19 successful outputs and 3 expected rejections |
| Expression generator | 1 | 1 | Input 0 produced 128 print statements. Their content was not graded |
| Silent modules | 45 | 45 | Successful exit and empty stdout and stderr |
| **Total** | **103** | **131** | **110 successful exits and 21 expected refusals** |

For 44 of the 45 silent modules, the test also linked a small pure client
against the exact Comb produced by Bee. Each client invoked one function
and compared a typed JSON result with a freshly written expectation.
All 44 passed. These extra calls are separate from the 131 direct runs.
The remaining file, [physics.bee](../../b_lang/truths/physics.bee),
declares constants only. Its values received no independent check.

### Historical expectations

The driver reads [First Try tasks](../first-try-100/tasks.py) as literal
data from commit `7aed498`. It checks the hash of the
[original harness](../first-try-100/harness.py) and reproduces its line
trimming and allowance for printing whole-valued decimals as integers.
All 33 passed both that rule and the stricter byte comparison. Every
selected task uses the study's default empty stdin. The original A/B
pool contained 50 tasks. The 17 outside Preview remain in the
[other workflows inventory](cross-workflows.md). This replay measures
frozen submissions with current tools. It cannot change the original
first-attempt scores or establish a fresh blind result.

For seven programs the driver transcribes expectations from hash-checked
tests at the same commit.

- [Payment reconciliation](../../tests/test_payment_reconciliation.py)
  covers the original sample, an empty batch, the maximum refund,
  compensating posting errors, malformed records and truncated input.
- [Dynamic collection keys](../../tests/test_dynamic_subscript_preview.py)
  cover valid, absent and wrongly typed keys for lists and dictionaries.
- [Record updates](../../tests/test_record_update_preview.py) check
  preservation of an integer above 2⁵³, the original record and a rejected
  tag type.
- [Dictionary membership](../../tests/test_dict_membership_preview.py),
  [lexical scope](../../tests/test_lexical_contract_preview.py) and
  [pure shadowing](../../tests/test_numeric_scope_preview.py) supply
  the remaining three outputs.

The rejection checks require exit 1, empty stdout and the expected
diagnostic code or type detail. Numeric JSON checks distinguish integers
from booleans and floating-point values.

### Current probes and runtime agreement

The new cases include a Queen’s Hive address completion, Swedish tab
lookup, an empty search result and a separate layout prefix sum. They use
synthetic inputs with no browser or network calls. Other probes cover
ledger arithmetic, malformed transactions, compiler diagnostics,
contracts, date handling and historical function modules. One successful
call per module leaves most of its input domain untested.

The reference engine ran the frozen Comb. The standalone Bee tool ran
its independently built Hive with a SHA-256 pin. Across the 131 direct
trials both paths agreed on exit status, stdout and stderr. This comparison
uses shared VM semantics and the same checked intermediate bytes. Only
the separately recorded expectations above assess correctness.

## Reproduce

Use the trusted standalone executables and the two checkouts described in
[COVERAGE.md](COVERAGE.md). The driver requires only Python's standard
library and Git. Use a new report filename.

```sh
python3 -I -B experiments/toolchain/executable_behavior.py \
  --engine ./bvm --bee ./bee --queens ../queens-hive --out execution.json
```

The driver verifies the 432-path inventory, the accepted path-to-Comb
map and the study data before grading. It builds from checked Git
archives. Console I/O is allowed. The selected files use no foreign
providers, source imports or additional permissions. Executions have
empty search paths, private working directories, fixed stdin and a
30-second timeout per command. A trusted compiler and VM are required.
Environment isolation alone does not provide a security sandbox.

Every path retains its own outcomes in the JSON report. Build errors,
missing expected cases, crashes, changed output, unexpected success and
unsuccessful function probes produce a nonzero exit. The recorded macOS
ARM64 run took 6.45 seconds. A second pair of binaries produced identical
Hive bytes and execution results for every path.

| Recorded input or report | SHA-256 |
| --- | --- |
| Accepted source paths and Comb digests | `4c808ec05577da5c5e41f332844a385a132752fadca5fb68e62407e15cfc0d10` |
| Production engine | `1daee6342a500bfc450d8e0a5f391e4b8a2c9fd6c347cb0894036bb95c5a99ef` |
| Standalone Bee | `10d616b478c3f107011c04a840834744ca0742036c2c972e87f2faf0ad0347b1` |
| Execution report | `48e5b0d778f6977dbd8981b5484e5d7bbcbe324409ae1068bb42d3ac1cf09966` |
