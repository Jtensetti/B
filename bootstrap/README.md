# A Bee compiler written in Bee

[compiler.bee](compiler.bee) reads a single UTF-8 Bee program from standard
input and writes one JSON line. On success that line is a **Comb** with
the BIR v2 schema. On rejection it contains an error code and a one-based
source line. The compiler runs on the same virtual machine as the program
it emits. It can rebuild itself with the original source compiler removed
from the execution path.

## Try it

Run from the repository root with a matching standalone `bvm` on PATH.
The first command builds the compiler once. Keep the resulting portable
Hive with a compatible engine.

```sh
bvm build bootstrap/compiler.bee --target hive -o compiler.hive
bvm run compiler.hive < bootstrap/quote.bee > quote.comb
bvm check quote.comb && printf '700,100\n350,100\n1050,100\n' | bvm run quote.comb
```

[quote.bee](quote.bee) computes a batch cost using illustrative integer
rates of 3 units per input token and 12 per output token. It expects two
comma-separated counts per line. The example prints `[3300,2250,4350]` and
`9900`. These rates are sample data.

```sh
bvm run compiler.hive < bootstrap/compiler.bee > generation1.comb
bvm run generation1.comb < bootstrap/compiler.bee > generation2.comb
cmp generation1.comb generation2.comb
printf 'print missing\n' | bvm run generation2.comb
```

The two files should match. The last line should print
`{"error":"E_NAME","line":1}`. A diagnostic is a successful response from
the compiler process. Check the JSON before treating its output as code.
The example uses `bvm check` to validate the wire format before execution.
Stream into a fresh destination so a rejection cannot replace a working
artifact. Run only trusted programs.

## Contract for code generators

Use one expression per physical line, ASCII identifiers, UTF-8 strings and
no comments. Declare names before use. A function can call itself. Every
parameter and result has an explicit type. A function header ending with
`=` can be followed by local `let` lines and one final expression.
Use fresh names for parameters, locals and comprehension variables.

| Form | Accepted core |
| --- | --- |
| Types | `Int`, `Bool`, `Text`, declared records and nested `List[T]` |
| Statements | `record`, `fn`, inferred `let`, `assert`, `print` |
| Data | Decimal integers, strings, `true`, `false`, nonempty homogeneous lists, named record literals with all fields, field access |
| Control | `if … then … else …`, `and`, `or`, `not`, comparisons, membership, indexing with `??`, `[expr for x in xs where test]` with optional filter |
| Arithmetic | Integer `+`, `-`, `*` and unary minus. Text and lists also support `+` |
| Input and conversion | `read_input()`, `write_json`, `spell`, `as_integer` |
| Text and collections | `cut_text`, `swap_text`, `stitch`, `begins_with`, `finishes_with`, `has_text`, `strip`, `tally`, `steps`, `line_up` on text lists |
| Numeric helpers | `total` on integer lists, `pick_low` and `pick_high` on two integers |

Use literal Unicode and the string escapes `\\`, `\"`, `\n`, `\r`, `\t`.
Parenthesize a membership expression in a local binding to keep the full
Preview reader from treating `in` as a binding separator. A named record
literal evaluates its fields in name order, then the type guard restores
declaration order. Optional indexing produces an inferred optional value.
Use a fallback of the element type before arithmetic.

| JSON field | Meaning |
| --- | --- |
| `schema` equal to `"bir"` | Comb. Expect `version` 2, `execution_rules` 1 and `language_edition` equal to `"0.39-preview"` |
| `error` | `E_SYNTAX`, `E_NAME`, `E_TYPE` or `E_ASSERT` |
| `line` | One-based physical line associated with the failure |

The compiler checks known integer and Boolean expressions in assertions,
including earlier constant bindings and short circuit decisions. It leaves
other assertions to the runtime. In particular, the full front end can
reject more constant text and list assertions before earlier I/O. Use the
full checker for production. The subset omits imports, host libraries,
modules, explicit Option annotations, floats, units, enums, general
contracts and web views. It uses recursive parsing and intermediate lists,
so very large, deeply nested or untrusted inputs need separate resource
controls. An empty PATH does not isolate a process from the operating system.

## How to change the compiler

The lexer emits tokens per line. `surface` identifies positions outside
nested delimiters. `decompose` finds the outer operation and its operands.
`expression` applies lexical scope, including the source-first rule for
comprehensions. `lower` checks the resulting types and emits Comb nodes.
`statement` and `program` build the module in declaration order. Names,
function signatures and record layouts have separate entries in the
symbol table. Only identifier and type tokens and numeric or Boolean
facts go into that table.

Keep the implementation inside the subset it compiles. A language extension
must reach the previous generation before the compiler source can rely on
it. Use the [verification instructions](../experiments/self-compile/README.md)
to check each transition.
