# A Bee compiler written in Bee

[compiler.bee](compiler.bee) reads a single UTF-8 Bee program from standard
input and writes one JSON line. On success that line is a **Comb** with
the BIR v2 schema. Modules can request local imports. A rejection includes
an error code and a one-based source line. The compiler runs on the same virtual machine as the program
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

## Compile a reconciliation job

The [payment journal](../examples/payment-reconciliation/journal.bee)
decodes typed records, checks the amount and control columns, computes
filtered reductions and exports a typed dictionary. Run the existing
source through the frozen compiler without translating it.

```sh
bvm run compiler.hive < examples/payment-reconciliation/journal.bee > journal.comb
bvm check journal.comb && bvm run journal.comb <<'JSON'
[
  {"kind":"sale","amount_ore":2500,"control_ore":2500,"manual":true},
  {"kind":"refund","amount_ore":750,"control_ore":-750,"manual":false}
]
JSON
```

The report should show two rows, one manual transaction and a net
amount of 1750 öre. The guards in the Comb still run on new input.

## Compile decisions from examples

The compiler derives a conditional expression from scalar input and output
examples. It can reuse named groups and domains, resolve explicit corrections
with `was`, and extend an existing Boolean function with `also`. Each
accepted example remains in the Comb as an executable check. Use `know`
to load one of the bundled source packages `calendar`, `kalender`,
`currencies` or `physics`. Repeated requests load each package only once.

```sh
bvm run compiler.hive < examples/learn/biljett.bee > biljett.comb
bvm check biljett.comb && bvm run biljett.comb
```

The [ticket program](../examples/learn/biljett.bee) changes a previous
Sunday price and uses the weekend group from the Swedish calendar.
It should print `20` and `110` on separate lines.

For `by examples`, use one example per line with literal `Bool`, `Int` or
`Text` arguments and results. The search considers Boolean predicates,
text equality and group membership, integer thresholds and equality,
pairs of predicates and bounded integer intervals. It tries up to four
branches with a combined cost of ten, charging one point for each branch
and each predicate. Among solutions at the lowest cost it prefers the
most frequent fallback value. Multiple rules can satisfy the same finite
set of examples. Test unseen inputs and boundary cases independently.

## Contract for code generators

Use UTF-8, omit comments and declare names before use. A function can
call itself. Give parameters and results explicit types. Prefer ASCII
identifiers. The lexer also accepts `åäöÅÄÖæøÆØ`. Use a capital ASCII
letter to start a record name. Use fresh parameter, local and binder names.

Start each statement on its own line. A function header ending with
`=` can be followed by local `let` lines and one final expression.
Delimited expressions can span multiple lines. A new line can start
with `then` or `else`. An inline `let` can continue on a new line after
`in`. Separate match arms and enum variants with commas.

| Form | Supported subset |
| --- | --- |
| Types | `Int`, `Float`, `Bool`, `Text`, `Any`, declared records and enums, `Option[T]`, `List[T]`, `Dict[Text,T]` |
| Declarations | `record`, `enum`, `fn`, inferred or annotated `let`, `permit`, `domain`, `group`, scaled `unit` |
| Data | Decimal integers and fixed-point literals, strings, booleans, `none`, homogeneous lists and dictionaries, record constructors, field access and `with` updates |
| Control | Conditionals, comparisons, Boolean operators, membership, indexing with `??`, `cases`, enum `match`, local `let … in` |
| Collections | Filtered list and dictionary comprehensions, `count adjacent`, `count earlier`, integer `summarize` with `count`, `sum`, `min`, `max`, filters and defaults |
| Arithmetic | `+`, `-`, `*`, `/`, `%`, unary minus, unit conversions, money and currency rates. Text and lists support `+` |
| Decisions | Scalar functions declared with `by examples`, `was` revisions, `also` on Boolean functions and four built-in `know` packages |
| Checks | `assert`, `example`, `probe`, `pure`, scalar `requires` and `ensures`, `next` declarations for previously defined functions |
| Input and conversion | `read_input`, `read_bytes`, `next_line`, `read_json`, `write_json`, `write_typed_json`, `spell`, `spell_value`, `as_integer`, `as_decimal`, `show_decimals` |
| Text and collections | Split, join, replacement, case conversion, trimming, string tests, `tally`, `steps`, `line_up`, `labels`, `contents` |
| Numeric helpers | `total`, `pick_low`, `pick_high`, `magnitude`, `keep_between`, rounding, Euclidean division and signed remainders |

Use literal Unicode and the string escapes `\\`, `\"`, `\n`, `\r`, `\t`.
Parenthesize a membership expression in a local binding to keep the full
Preview reader from treating `in` as a binding separator.

An annotation supplies the schema for a decoder, as in
`let rows: List[Entry] = read_json(read_input())`. Without a context the
decoder returns `Any`. Dictionary and list lookups return optional values.
Use a fallback of the element type before arithmetic. Constructors with
parentheses evaluate arguments in declaration order. A record literal
using equals signs evaluates its fields in name order, then its type guard
restores declaration order.

| JSON field | Meaning |
| --- | --- |
| `schema` equal to `"bir"` | Comb. Expect `version` 2, `execution_rules` 1 and `language_edition` equal to `"0.39-preview"` |
| `imports` | Local module requests for the driver. Each includes the alias, relative path and source line |
| `error` | Diagnostic code such as `E_NAME`, `E_TYPE`, `E_ASSERT`, `E_EFFECT`, `E_UNIT` or `E_EXHAUSTIVE` |
| `line` | One-based physical line associated with a diagnostic. Multiline expressions can point to the final line |

The stdin compiler requests module resolution through its driver.
Use the driver's Bee frontend for programs that import functions.
The linked input format `@bee-modules/1` is internal to the driver.
It contains trusted names, signatures and effect declarations.

## Limits

The supported subset still differs from the full Preview checker.
The compiler proves some integer and Boolean assertions, detects
contradictory integer bounds and checks known precondition failures.
General proofs, option narrowing, numeric widening across all nested
types and example validation remain incomplete. The full checker can
reject a program before I/O where this compiler leaves a runtime check.
Use the full checker for production.

The compiler currently omits foreign library declarations, web views,
tagged conversions, `also like`, `also keeping` and some numeric literal
formats. Synthesis uses the supplied scalar examples and earlier declarations.
The full compiler can also use hints from comparisons elsewhere in the program.
Error line numbers after a `know` declaration refer to the expanded source.
Recursive parsing, decision search, integer arithmetic and intermediate lists
require resource controls for large or untrusted inputs. An empty PATH does not isolate a process from the operating system.

## How to change the compiler

`tokenize` and `continuation` turn physical lines into statements.
`surface` identifies positions outside nested delimiters.
`decompose` finds the outer operation and its operands.
`expression` applies lexical scope and passes expected types into
contextual decoders. `lower` checks the resulting types and emits Comb
nodes. `statement` and `program` build the module in declaration order.

The symbol table keeps names, function signatures, record layouts,
variants, effect information and constant facts in separate entries.
Text values in domain and group entries escape delimiters.
The currency, dimension and scale tables in `compiler.bee` mirror the
[Preview data](../b_lang/nativevm/source-units.json). Keep them in sync.
The `knowledge` function embeds the matching [source packages](../b_lang/truths).
Literal quantities retain integer numerators and denominators through
scaling and conversion before emission.

Keep the implementation inside the subset it compiles. Use the
[verification instructions](../experiments/self-compile/README.md)
to test each transition. The [data cases](../experiments/self-compile/extra-data.json)
and [decision cases](../experiments/self-compile/extra-decisions.json) include
both executable programs and required rejections. Accepted cases
must match the seed Comb byte for byte and produce the expected output.
