# What does it cost to inspect a program?

The [frozen inventory](COVERAGE.md) starts with 432 source paths.
The two compilers accepted 103 under the standalone Preview edition.
Only those programs have matching Comb artifacts for these tests.
All 329 joint rejections remain outside the indexing result.

The original reader rejected four of the 103 builds, including both
eligible Queen’s Hive sources. The revised [reader](../../bootstrap/bir/index.bee)
handles those constructors and matches. Every index matched a separate
Python walk. All 103 compact views restored their canonical index bytes.
The seven contemporary programs below are a separate engineering sample at `8900383`.

| Programs | Source tokens | Comb tokens | Index tokens | Row tokens | Rows smaller than source |
| --- | ---: | ---: | ---: | ---: | ---: |
| 103 frozen paths | 20,761 | 136,839 | 44,096 | 20,210 | 20 |
| 7 contemporary tools | 53,636 | 339,897 | 41,093 | 16,462 | 7 |

Compact rows saved 23,886 tokens relative to the original index across
the 103 paths. In 83 programs, the source itself was cheaper to read.
The entire net saving against source comes from one large compiler file.
Removing it leaves a **5,079-token increase** over source on the other
102 paths. Even in aggregate the rows occupied 66,063 bytes against
64,970 source bytes. Only the index can be restored. An index lacks
function bodies and cannot replace source for an edit.

## Changing a function or global binding

For every existing fn or let, the test asked for the transitive consumers
through calls and reads. It compared each ordered reply to a reverse
graph built independently from the Comb. Five frozen programs contained
no such declaration. The first row includes 41 cases where every
statement was selected. A single query may cover most of a program.

| Programs | Queries | Selected / possible statements | Pointer tokens | Selected statement tokens | Whole Comb tokens repeated per query |
| --- | ---: | ---: | ---: | ---: | ---: |
| Frozen | 319 | 1,545 / 8,411 | 16,885 | 1,351,630 | 4,932,703 |
| Contemporary | 429 | 6,503 / 63,010 | 55,642 | 10,131,050 | 52,926,568 |

The pointer reply lists positions, operations and names. Selected statements
are a Python serialization of the corresponding trees as a JSON array
with one trailing LF. It omits the envelope, type tables and other context.
Each column measures a separate payload. A model might need multiple
payloads, original lines, tests and tool calls. The experiment measures
neither successful edits nor total inference cost. It assumes unchanged
interfaces and effects. See [query limits](../../bootstrap/bir/IMPACT.md).

## Reproduce

Run from the root with a local Queen’s Hive repository containing
`2b7cb64b4603a4f0af6c0b389a828137b15c3141`. The [driver](index_cost.py)
checks the full inventory, rebuilds every eligible Comb against the
[existing hashes](checkpoint.json), runs the four tools with an empty PATH
and records every path, digest and error. The report must use a fresh path.
Omit `--tokens` for standard-library-only verification. The figures above
used tiktoken 0.14.0, o200k_base, encode_ordinary, including actual line endings.

```sh
python3 -I experiments/toolchain/index_cost.py --bee ./bee --queens ../queens-hive --tokens --out /tmp/bee-cost.json
```
