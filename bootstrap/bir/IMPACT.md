# Find consumers of a changed Bee implementation

[impact.bee](impact.bee) reads one JSON object with a full [BIR index](index.bee)
in `index` and a nonempty array of existing function or global binding names
in `changed`. It returns those declarations and every statement that can depend
on them through direct calls or reads of global values. An agent can use the
zero-based positions to fetch just these statements from the original Comb.

## Run the example

From the repository root, build both readers and the [variant fixture](variants.bee).

```sh
bee build bootstrap/bir/index.bee --edition 0.39-preview --target native -o bir-index
bee build bootstrap/bir/impact.bee --edition 0.39-preview --target native -o bir-impact
bee build bootstrap/bir/variants.bee --edition 0.39-preview --target comb -o variants.comb
./bir-index < variants.comb > variants.index.json
{
  printf '{"index":'
  cat variants.index.json
  printf ',"changed":["plus"]}\n'
} | ./bir-impact
```

The result contains triples of original statement position, operation and name.

```json
{"schema":"bir.impact/1","changed":["plus"],"affected":[[3,"fn","plus"],[4,"let","base"],[5,"fn","apply"],[6,"fn","adjust"],[7,"print",""],[8,"print",""],[9,"print",""]]}
```

Here `base` calls `plus`, `apply` reads `base` and calls `plus`, and `adjust`
calls `apply`. The search includes consumers of those values. Unchanged
inputs to `plus` are outside the search. Multiple paths produce one row.
The result sorts root names and preserves statement order. Example checks
retain the target name. Anonymous statements have an empty name.

## Boundaries

Use this for an existing implementation change with unchanged public
signature, contracts and effects. The algorithm follows the supplied graph
in reverse, first scanning in declaration order, then repeating until no
new declarations are reached. Each repeat adds at least one previously
unseen name or stops. It handles recursion and resolved cycles. It includes
possible calls in branches even if a particular input never takes them.

Keep the index paired with the exact Comb from which it was built. The
reader cannot find omitted edges or infer dependencies through external
state, the ordering of effects or a changed type. Regenerate the index for
additions, deletions, renames, schema or effect changes. Full compiler
checks and tests are still needed.

Input is `bir.index` v1 for BIR v2, execution rules 1, edition 0.38 or
0.39-preview, up to 1,024 statements. Expand a compact row index first.
Root names must be distinct. The reader checks positions, declaration
names, record and enum lists, operation kinds, duplicate edges and
resolution of every call and read. Calls must resolve to functions and
reads to global bindings. An example target must appear in its calls.
Resolved forward edges can be analyzed even though the source indexer
enforces declaration order. The reader relies on the indexer for lexical
scope, types, contracts and effects. It does not validate all metadata or
detect duplicate JSON keys. A rejected request exits with a diagnostic on
stderr and no JSON output.

## Verification and sample costs

```sh
python3 -I bootstrap/bir/verify-impact.py --bee ./bee --seed ./bvm
```

[verify-impact.py](verify-impact.py) compares both compilers' Comb bytes
and checks a native executable plus the seed VM against a separate Python
reverse-adjacency walk. The 42 valid requests include recursion, repeated
example targets, a 1,024-name chain, shuffled inputs and cyclic graphs.
Another 42 invalid requests must fail in both engines.

On macOS arm64, both compilers emitted a 29,145-byte impact Comb.
The measured [Bee compiler](../compiler.bee) had 231 statements, a
724,890-byte Comb and a 70,472-byte index. Its Comb SHA-256 was
`ed96b7f0f3447753593fefa84c097a70f6228b32147a1204d67d483879fd85f2`.

| Changed function | Selected statements | Output bytes | Selected statement JSON bytes | Median ms |
| --- | ---: | ---: | ---: | ---: |
| `expression` | 15 | 414 | 117,911 | 14.462 |
| `compile` | 2 | 99 | 5,213 | 15.651 |
| `lexChars` | 89 | 2,139 | 429,606 | 14.742 |

Timing covers seven fresh native processes per request including startup,
reading the index, analysis and collecting output. Index generation and
statement retrieval are separate. The selected statement size uses a compact
UTF-8 JSON array re-encoded by Python. The small response contains pointers
only. No model accuracy, token costs or end-to-end editing times were measured.
