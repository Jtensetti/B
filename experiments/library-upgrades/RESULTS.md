# Detecting dependency regressions before application startup

The population was fixed in the [protocol](PROTOCOL.md). It contains eight independent provider edits, each replayed on three archived clients. The programs implement delivery quotes and payroll. The faults change units, monetary scale, business rules or function signatures. All baseline clients passed their original final task.

| Check | Faults caught | Clean controls accepted |
| --- | ---: | ---: |
| B strict checker and qualified dependency calls | 24/24 | 18/18 |
| Go, archived clients, `go vet .` | 3/24 | 12/12 |
| Rust, archived clients, `cargo build` | 2/24 | 12/12 |
| Go, direct provider tests with the same inputs and outputs | 3/3 applicable edits | Both unmodified providers |
| Rust, direct provider tests with the same inputs and outputs | 2/2 applicable edits | Both unmodified providers |

B caught six signature faults during compilation. The other 18 detections required executing an isolated dependency operation with known inputs and comparing its result against the stored output. The clients themselves never ran during candidate verification. Each B client accepted its original providers, comments, and a code change with equivalent arithmetic. For example, the distance provider returned 641.3813536637646 before a change and 641381.3536637645 afterwards.

The ordinary Go and Rust checks used their respective archived solutions to the same tasks. Several of those programs never call a changed provider directly. The last two rows give both languages the same input/output knowledge as B for their directly owned providers. All five such changes were detected. The two comparisons answer different questions. The injected edits were public when the dependency examples were chosen. These data establish the 99% threshold on the registered finite suite. Population-wide sensitivity, unseen inputs, model token use, speed and an advantage over equivalently tested Go or Rust remain open.

## Language compatibility

Rust lets each crate choose its edition and requires crates using different editions to interoperate. The Go 1 compatibility promise covers unchanged source using the language and its core API, with documented exceptions. B's proposed contract covers both source and archived executable BIR. Clients, providers and their consumer examples can travel together. The historical replay checks today's implementations against the original program outputs and exit status. [Rust Edition Guide](https://doc.rust-lang.org/edition-guide/editions/index.html) · [Go 1 compatibility](https://go.dev/doc/go1compat) · [B compatibility](../../docs/compatibility.md).

## Reproduction

Use an editable installation, Node with the study dependencies, the .NET 10 SDK, Go and Cargo. The local measurement used Go 1.24.5, rustc 1.100.1, .NET 10.0.404 and Python 3.12.14. Restore Cargo dependencies for the archived Rust clients if running offline.

```sh
python -m pip install -e .
npm ci --prefix experiments/sibling/environment --ignore-scripts
python experiments/library-upgrades/replay.py --out b-results.json
python experiments/library-upgrades/baselines.py --out compiler-baselines.json
python experiments/library-upgrades/peers.py provider-tests.json
```

[Per-client results and diagnostics](results.json) · [Original upstream edits](../sibling/border/seeds.json) · [Earlier B result without qualification](../sibling/border/RESULTS.md)
