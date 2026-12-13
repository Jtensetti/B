# Static checks of the 208 foreign-dependent sources

The [workflow inventory](cross-workflows.md) left 198 explicit host
imports and 10 native-provider inputs untested. This follow-up uses the
same files at `7aed498`. Each row is a path, including repeated study
submissions. **145 passed the regular hosted compiler and produced Python
code.** No applications or foreign implementations were executed.

| Route | Paths | Evidence |
| --- | ---: | --- |
| Standard hosted compiler, no diagnostics | 143 | Bee type checking, Python source generation and bytecode compilation |
| Standard hosted compiler, diagnostics | 2 | Generated Python with 10 dynamic-type and 5 unchecked-foreign warnings across the two journey submissions |
| Regular hosted rejection | 14 | An unavailable Python dependency stopped compilation |
| Experimental interface reader | 38 | Generated Python against locally scanned declarations |
| Experimental interface rejection | 1 | The live hosted compiler rejected `read_input` in the Node interoperability client |
| Native providers | 10 | Parsed calls and checked names and arities against archived declarations only |
| **Total** | **208** | **0 packaged executables, 0 programs executed** |

### Interpreting these results

The 145 regular builds include code that depends on runtime packages
and language bridges. Compilation cannot establish whether those
packages load or behave as expected. The two warning-bearing outputs
would fail a strict warning gate. The original lab environment lacked
NumPy, pandas and SciPy. Record each failure at its first reported
dependency. The 14 rejections do not establish that the source contains
an error.

The separate interface experiment uses the current Bee checker and
Python generator. Only inside that isolated worker, the driver replaces
the ordinary adapter discovery functions with readers for the observed
declaration forms in the pinned Go, Rust and C# source. It reads class
and method names and maps parameter and result types. This limited
reader cannot validate the foreign implementation, build tags, generated
exports, overloads or binary calling conventions. For the quoted Go
`net/url` import it uses the tracked Go signature catalog. These 39
trials must remain separate from standard compiler support.

For the other 10 inputs, the driver parses Bee source and inspects
qualified calls and consumer examples. The four benchmark clients use
the meter and compression declarations from
[compare_native.py](../bee-rust-replacement/native/compare_native.py).
Three SQLite clients and three consumer contracts use the provider JSON
in [native_sqlite_smoke.sh](../../packaging/native_sqlite_smoke.sh) and
[native_sqlite_window_smoke.sh](../../packaging/native_sqlite_window_smoke.sh).
Neither script runs. Matching a name and parameter count leaves argument
types, linkage and contract behavior open.

### Reproduce

Use the trusted project checkout and an existing environment with Lark.
Choose an empty report path outside a Bee project.

```sh
python3 -I -B experiments/toolchain/foreign_workflows.py --out /path/to/foreign/results.json
```

The driver checks frozen source hashes and reads tracked manifests and
interface files through Git. It adds the pinned shipping workspace for
the two shipping solutions, uses tariff v2 for the upgrade submissions,
and exposes each sibling task's own library root. An initial run without
those workspace paths generated 141 regular outputs and reported four
additional missing imports. No original files changed.

Each worker runs with an empty PATH, private home and temporary storage.
An audit hook blocks subprocesses, sockets and execution of source from
the extracted tree. These protections require a trusted interpreter and
compiler. Python module discovery reads syntax and adjacent stubs. The
driver neither installs dependencies nor runs build scripts. Generated
code is compiled in memory and discarded. Its SHA-256, size and
diagnostics remain in the report alongside each rejected input.
An infrastructure error or a native call mismatch returns a nonzero
exit status. An ordinary compiler rejection remains visible in the report.

## Replay with installed scientific libraries

A second virtual environment on macOS ARM64 had Python 3.14.6, Lark 1.3.1,
NumPy 2.5.5, SciPy 1.18.1 and pandas 3.1.2. With the same sources and
the installed packages, the regular hosted compiler produced 159 Python
outputs. Of these, 143 were free of diagnostics. All 14 previously blocked
clients now compiled with unchecked foreign calls. The interface-only
results and native call counts above stayed the same.

A [separate execution driver](scientific_clients.py) then ran 16 trusted
clients through the hosted CLI with the installed libraries. This includes
those 14 and two pandas clients behind local Python wrappers. It verified
source hashes, compared stdout lines to existing answers or integer
formulas, and required exit zero. The [16 results](scientific-macos.json)
all matched. One program deliberately computes 0/0 to count missing
values. Its NumPy division warning remains in the report. The workloads
include a 1,048,576-row CSV, a 67,108,864-element array and a sliding
maximum filter. These are local hosted calls. No packaging, isolated
replay, Linux resource gate or provider-free execution is implied.

Run on a trusted Unix checkout with the dependencies above. The large
arrays can require more than a gigabyte of working memory.

```sh
python3 -I -B experiments/toolchain/scientific_clients.py --out science.json
```
