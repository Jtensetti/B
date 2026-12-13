# Read and change a Bee implementation

A linked Preview driver built with `packaging/link_bee.py --with-bir`
can return the affected source and prepare a replacement file. Start
with the [variant example](variants.bee). Run from the repository root.
Use a new location for any candidate. The shell truncates a redirected
file before Bee can read it.

```sh
bee bir focus bootstrap/bir/variants.bee plus
```

The `bir.focus/1` reply contains the complete file SHA-256, requested names
and a list of statements. Each row gives the zero-based statement index,
operation, name, first and last one-based source lines and exact source text.
Lines include their terminators. Interior blank lines, a UTF-8 BOM on line
one, CRLF and a missing final newline survive. Intervening blank lines
outside the selected declarations stay in the original file.

For the exact example file at this revision, save this as `change.json`.

```json
{"schema":"bir.edit/1","source_sha256":"ca2ead5a986f77584882f5e8fc9affebedf58eaa272adbeb179dc2f8764f746f","edits":[{"index":3,"source":"fn plus(x: Int) -> Int pure requires x >= 0 = x + 2"}]}
```

```sh
work=$(mktemp -d)
bee bir edit bootstrap/bir/variants.bee change.json > "$work/candidate.bee" &&
  bee check --json "$work/candidate.bee" &&
  bee run "$work/candidate.bee"
```

The three results change from 7, 13, 7 to 7, 14, 8. Only the last
command runs the candidate. Verify a program's expected behavior before
adopting it. Check the original digest again at publication if another
writer could have modified the file.

## What Bee checks

* The driver reads the original once. The Bee compiler emits the Comb
  and statement ranges from the same parsing pass via an internal
  `@bee-spans/1` request. Ordinary builds reject this control header.
  Source maps leave the ordinary Comb format unchanged.
* The [index](index.bee) and [reverse traversal](IMPACT.md) select possible
  consumers of existing functions and globals. The [source reader](focus.bee)
  checks row order and line ranges. The reply omits independent declarations
  and dependencies outside the reverse closure. It may need more context
  before an edit.
* The patch must reference the identical source snapshot. Even a blank
  line changes its digest. Every index must be unique and identify an
  existing fn or let. The [editor](edit.bee) applies replacements together,
  keeping the original final line ending of each replaced statement. A new
  declaration may span more or fewer physical lines. A replacement must
  be nonempty and cannot end in extra blank lines.
* The driver recompiles the candidate. After masking only edited expression
  bodies, the two compilations must agree on every serialized BIR field,
  including types, parameters, contracts, statement order and other bodies.
  Direct and transitive effect lists must also agree for every statement.
  Unknown or duplicate patch fields, stale inputs, invalid code and
  incompatible changes exit with a diagnostic and no candidate on stdout.

These are structural checks on the compiler output. They cannot establish
behavior, timing, call counts, preservation of source-only annotations or
the absence of runtime faults. A replacement can still return a wrong
answer. The CLI writes candidates to standard output and never publishes
one. It accepts a single Preview source. Linked libraries, imports, `also`,
`know`, `next`, synthesized examples and corrections require source
relationships outside this mapping. The tool rejects these cases.

## Verification

```sh
python3 -I bootstrap/bir/verify-edits.py --bee ./bee
python3 -I experiments/toolchain/source_focus.py --bee ./bee --queens ../queens-hive --out /tmp/bee-source.json
python3 -I experiments/toolchain/pollen-edit/check.py --bee ./bee
```

The last two commands accept `--tokens` with tiktoken installed.
The source test rebuilds all 103 accepted frozen Preview paths of 432.
It checks each Comb digest. Because source queries have no edition flag,
it reads identical source bytes outside project manifests. Of 103 paths,
93 yielded exactly the expected text for all 303 named roots queried
together by file, five had no named root and five were refused with
`E_SPANS`. Six additional boundary probes cover original byte handling.

On the mapped compiler at `8a4cfd7` the full source used 33,468 o200k_base
tokens. Queries about `compile`, `expression` and `lexChars` used 379, 5,355
and 19,543 tokens including JSON. Asking about *every* name in each of
the 93 frozen files cost 31,927 tokens against 19,922 for source.
The full file was cheaper on 92 paths in this stress test.

## One authoring exercise

Two fresh agents each got one attempt to add opt-in comments to the
Pollen compiler at `8900383`. Both received the function name and index,
digest, a description of available helpers and the same behavior request.
One received the entire file. The other received just the JSON window
from `bee bir focus ... compileTheme`. Neither had a compiler, tests or a
retry before submission. The 24 inputs and two output modes were fixed
before either attempt. The original implementation with independently
preprocessed input supplied the expected bytes. The two patches are
[full](../../experiments/toolchain/pollen-edit/full.json) and
[focused](../../experiments/toolchain/pollen-edit/focus.json).

| Input | Context tokens | Patch tokens | Exact output matches |
| --- | ---: | ---: | ---: |
| Full file | 9,842 | 362 | 48 of 48 |
| Source window | 410 | 385 | 48 of 48 |

The 48 cases have 12 distinct reference outputs. This is one change task
with one attempt per condition. Counts cover only the payloads shown,
using tiktoken 0.14.0 and o200k_base. Shared instructions, reasoning,
requests and tool costs are excluded. The test replays the saved edits.
It leaves the Pollen grammar shipped by this repository unchanged.
