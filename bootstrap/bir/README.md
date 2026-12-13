# A declaration and dependency index for BIR

[The reader](index.bee) takes one UTF-8 JSON Comb on standard input and writes one `bir.index` v1 JSON object. A tool can use the index to find a function, its parameter types, contracts, callers and potential effects before loading selected expression trees from the original Comb. The reader traverses data without executing the program it describes.

## Inspect code without running it

Build a standalone Bee driver with `packaging/link_bee.py --with-bir`
and an approved compiler Hive as described in the [linker](../../packaging/link_bee.py).
The linker compiles six Bee programs with that compiler, embeds their
compact artifacts, then checks the linked executable before publication.
The resulting commands do not run the inspected program or load adjacent tool files.

```sh
bee bir impact bootstrap/bir/variants.bee plus
bee bir index bootstrap/bir/variants.bee > index.json
bee bir rows bootstrap/bir/variants.bee > rows.json
bee bir expand rows.json > restored.json
cmp index.json restored.json
```

The [impact query](IMPACT.md) identifies possible consumers after changing
a function body or global value. The [compact format](ROWS.md) preserves
the index including contracts. Both commands also accept standalone Comb.
The source route uses the project edition and the linked compiler.
[Cost and coverage](../../experiments/toolchain/index-cost.md) include all
eligible paths, all declaration queries and the cases where source costs less.

For source changes, use [focus and edit](SOURCE.md) to request the exact
lines and prepare a checked candidate against the same source digest.

## Build and use

Run from the repository root with the self-built Bee compiler. The resulting executable can be moved to another directory on the same platform. Reading Comb needs no source files, Python or compiler on PATH.

```sh
bee build bootstrap/bir/index.bee --edition 0.39-preview --target native -o bir-index
bee build bootstrap/quote.bee --edition 0.39-preview --target comb -o quote.comb
./bir-index < quote.comb > quote.index.json
```

The [batch quote](../quote.bee) generates these two adjacent entries. To trace the cost of a token, a reader can follow `costs` to the calculator `cost` and the input collection `rows`. The latter calls `usage` while reading standard input. Looking at `cost` alone would miss the input parser.

```json
[
  {"index":3,"op":"let","name":"rows","type":"List[Usage]","parameters":[],"api_types":[],"requires":null,"ensures":null,"calls":["usage"],"reads":[],"direct":["stdin.text"],"effects":["stdin.text"]},
  {"index":4,"op":"let","name":"costs","type":"List[Int]","parameters":[],"api_types":[],"requires":null,"ensures":null,"calls":["cost"],"reads":["rows"],"direct":[],"effects":[]}
]
```

In [the compiler](../compiler.bee), the `expression` function has 18 distinct direct callees, including itself. The index preserves that self-edge. Its `compile` entry in the measured build is shown below. The final print statement reads stdin and emits stdout. The function itself takes the source as an argument.

```json
{"index":229,"op":"fn","name":"compile","type":"Text","parameters":[{"name":"source","type":"Text"}],"api_types":["Text","Text"],"requires":null,"ensures":null,"calls":["at","dependencies","linkedSource","compileLines"],"reads":[],"direct":[],"effects":[]}
```

## Interpretation

- The envelope preserves `bir_version`, `language_edition`, `execution_rules`, named record fields, optional enum variants and statement order. The zero-based `index` selects the corresponding original statement. `type` is the declared result type or the expression annotation. `api_types` carries the source compiler's signature vector when present. Record entries preserve the runtime schema.
- `requires` and `ensures` retain the actual contract trees, or null when absent. The walk visits the precondition, body and postcondition in that order. `calls` lists distinct direct function targets. `reads` lists free references to preceding global values. Both lists use first occurrence order. Parameters, lexical bindings, match arm bindings, local iteration names and the postcondition result have their own scopes.
- `direct` lists explicit I/O and checks in traversal order. `effects` takes the union through function calls until no caller can gain a new effect. Its fixed order is `stdin.text`, `stdin.bytes`, `stdin.line`, `stdout`, `assert`, `example_check`, `requires`, `ensures`. Reading an existing global does not repeat the effects of constructing it. Both branches of a conditional contribute possible effects. The index does not predict which branch runs, prove purity, count calls or inventory all possible runtime failures.
- In [the recursion fixture](effects.bee), `recursive` calls itself, `more` and `number`. The reader derives `["stdin.line","requires","ensures"]` through those calls. A literal containing `read_input()` contributes no effect.

## Input boundary

This reader accepts the single-program, typed BIR v2 subset emitted for editions 0.38 and 0.39-preview with execution rules 1. It handles named and positional record constructors, enum constructors, exhaustive matches with optional final wildcards, functions, lets, prints, asserts, examples, marker statements, lexical binds, scalar operations, core words, direct calls, list and dictionary comprehensions, summaries and history predicates. It requires the compiler's ordinary declaration order and accepts self-recursion. There are limits of 1,024 statements, 256 summary fields and expression depth 128 with the root at depth zero.

The reader rejects linked modules, foreign symbols, native instructions, unknown operations, unsupported editions, missing required typed fields, malformed arities, duplicate declarations, unresolved globals and inconsistent call signatures at the level of target, arity and annotated result. The normal failure channel is exit 1, a diagnostic on stderr and empty stdout. Empty optional values represented as JSON null are treated as absent.

This is a structural view. It depends on compiler annotations and the runtime JSON reader. It does not recheck every operand type, validate every piece of optional metadata, enforce identifier syntax, detect duplicate JSON keys or preserve unknown annotations. Use the original compiler and VM checks when deciding whether to execute a program. The input format is raw Comb JSON. A Hive archive or executable must first yield its Comb.

## Reproduce the checks

[The verification script](verify.py) uses Python's standard library for testing only. Supply the self-built compiler as `--bee` and the reference compiler as `--seed`. The optional page example was built from Queen’s Hive revision `96b9c32af1e0c5e665a083ce814eba40c9c1d4be` using the reference compiler with edition 0.38 and target Comb on `engine/page.bee`.

```sh
python3 -I bootstrap/bir/verify.py --bee ./bee --seed ./bvm
```

The script compares the two compilers' Comb bytes, then checks the native reader against the seed runner and a separate Python oracle. The oracle traverses reachable functions from each statement independently. Four reordered JSON inputs must preserve meaning. All 65 malformed or unsupported Comb cases must emit a diagnostic without an index. Separate tests check exact restoration and 17 invalid inputs to the codecs.

The [variants fixture](variants.bee) exercises an out-of-order named constructor, a nullary variant, a discarded field, shadowing in just one match arm, and a wildcard. The reader checks constructor labels against declarations, including record field order, variant arity, branch coverage, placement of wildcards and arm-local scope. It retains the previous byte format for programs without enums.

## Earlier measurements before constructor and match support

On macOS arm64, the measured 15,055-byte source produced a 103,059-byte Comb with SHA-256 `48e83a373fcedd204d7c7bf77b901f13ca21103d953e31c3e75ecec457a31164` from both compilers. The self-built native reader, including its Go-based engine, occupied 4,764,085 bytes. The two compiler binary SHA-256 values were `bb72a637761124b8f16a68ee933b0e959586659bf78ba262a56b4b40ef5d8c64` for Bee and `1daee6342a500bfc450d8e0a5f391e4b8a2c9fd6c347cb0894036bb95c5a99ef` for the seed.

| Comb | Input bytes | Index bytes | Statements | Call edges | Global reads | Median ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reader itself | 103,059 | 20,566 | 74 | 103 | 15 | 16.265 |
| Recursion and contracts | 2,945 | 2,017 | 8 | 5 | 3 | 4.194 |
| Batch quote | 3,233 | 1,522 | 7 | 2 | 3 | 4.162 |
| Payment journal | 6,971 | 2,067 | 10 | 0 | 10 | 4.427 |
| Pollen compiler | 164,577 | 19,924 | 75 | 163 | 0 | 21.622 |
| Bee compiler | 728,152 | 70,559 | 231 | 847 | 0 | 113.706 |
| Queen’s Hive page | 126,318 | 19,615 | 74 | 54 | 52 | 20.719 |

Times are medians of seven fresh native processes after checking the result, including startup, piped input, parsing, indexing and output collection. Call edges and reads count unique targets per statement. The compiler index used about 9.7% of the original bytes. That measures representation size. No model session, token cost or downstream task accuracy was measured.
