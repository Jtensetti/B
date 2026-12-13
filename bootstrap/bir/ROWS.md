# BIR index rows

Two standalone Bee programs exchange the declaration and effect information
produced by the BIR index reader. Each invocation reads one JSON document on
standard input and prints one JSON document followed by a newline. Both use a
typed schema with arbitrary JSON for the contract trees.

```sh
bee build compact.bee --edition 0.39-preview --target native -o ./compact
bee build expand.bee --edition 0.39-preview --target native -o ./expand
./compact < index.json > rows.json
./expand < rows.json > restored.json
cmp index.json restored.json
python3 -I verify.py --seed /path/to/bvm --bee /path/to/bee
```

Run these commands from this directory. The Python test driver builds both codecs independently.
The tools run without Python.

## Reading bir.rows/1

The envelope carries `schema`, `edition`, optional `records`, optional `enums`
and an ordered `statements` array. The schema fixes the original `bir.index`
version to 1, BIR version to 2 and execution rules to 1. Edition is either
`0.38` or `0.39-preview`. A record is a pair of its name and an array of
field pairs. Fields and parameters are always ordered `[name,type]` pairs.
Absent records expand to an empty list. Enums keep their original structure,
including the difference between absent, null, empty and populated. A variant
without arguments retains its null fields.

```json
{"schema":"bir.rows/1","edition":"0.39-preview","statements":[["permit",""],["fn","currency_name","Text",[["code","Text"]]],["example_check","currency_name","Bool",{"calls":["currency_name"],"direct":["example_check"]}]]}
```

The first two cells are the operation and name. The third is the type.
Functions always have a fourth cell for parameters, including an empty array
for zero parameters. Other operations have no parameters and may omit an
empty type when there is no further data. The optional final object overrides
any of the defaults below. Empty arrays are significant as overrides.

| Key | Default |
| --- | --- |
| `index` | Zero-based row position |
| `api_types` | Function result followed by parameter types in order, otherwise `[]` |
| `requires`, `ensures` | `null`, explicit contract trees are preserved |
| `calls`, `reads`, `direct` | `[]` |
| `effects` | Same as `direct` |

The supported input is canonical JSON emitted by the index reader. Round
trips preserve that reader's exact bytes. Whitespace, key ordering and
alternate escape spellings in hand-written JSON are outside that guarantee.
The encoder compares the typed projection to the original parsed value, so
extra fields outside the schema are rejected. The decoder checks row sizes,
parameter shapes, envelope and metadata keys, and canonical enum structure.
Use a new schema version for extensions. Neither tool proves contracts or
recomputes dependencies and effects.
Function bodies omitted by the index reader cannot be recovered.
