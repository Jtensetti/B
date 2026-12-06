# Running a B program years after it was built

B's compatibility requirement is that a program written for a published source edition can be built again without edits. A program already distributed as an executable should continue to run with the same inputs on a compatible operating system and CPU. For pure B, the distribution can include everything it needs in one file.

## Build once

```sh
bvm build examples/contracts.bee -o answer
./answer
```

The executable contains the B engine, the checked BIR program and a checksum of the program. It needs no installed B, Python, Node, Go, network, source file or project manifest. On Windows use `-o answer.exe`. Keep a copy of the executable for each deployment platform. Code signing, operating system support and preservation of the file still matter. An external database, service or foreign library has its own lifecycle.

Download `bvm` for Linux, Windows or macOS from the [standalone builds](https://github.com/Jtensetti/B/actions/workflows/native-engine.yml). This executable includes a B parser, checker, BIR builder and interpreter. The source reader uses the recorded grammar features for the selected edition. Compiling and running an application requires only this executable. On Unix give the downloaded binary execute permission with `chmod +x bvm`. To build the compiler itself, run `CGO_ENABLED=0 go build -trimpath -o bvm .` in `b_lang/nativevm`. The TOML reader is vendored.

The complete `b-tools` archive includes `bvm` and the reference command `b`. This second command bundles CPython and the exact historical compilers, including the full editing and proof commands. It works without a system Python installation. Install the hosted tools into the environment of any external Python packages your application uses. Each external ecosystem retains its own runtime requirements.

## Move the program between platforms

```sh
b build examples/contracts.bee --target bir -o answer.bir
bvm answer.bir
bvm pack answer.bir answer
```

Archive `answer.bir` for execution by a compatible B engine on another operating system or CPU. The engine identifies the BIR wire version and execution rules and checks the operations before running the program. It accepts the original unmarked BIR v1 and v2 files. A newer source feature can run on an older engine when the compiler expresses it through operations and rules that engine implements. A native executable carries its own engine even when the feature requires a newer operation.

`b run FILE --backend native` runs source through this same engine during development. `b run FILE` retains its established Python-hosted path. Here, pure B means B code without a foreign library host. It can still read standard input and write standard output. Programs that call external libraries still use their respective hosts. The standalone build diagnoses a required foreign host.

## Keep the source rules with the project

`b editions` lists the offline source readers that ship with the tools. A project can record its source edition once in `b.toml` in its directory or a parent directory. Use `edition = "0.37"` for code targeting the unified 0.37 compiler at Git revision `9ae524f`. An explicit 0.33 selects the frozen 0.33 compiler, including its original Money arithmetic.

```toml
[language]
edition = "0.20.1"
```

An explicit `--edition` overrides the project manifest. The reference BIR builder uses the frozen reader for the selected edition. The independent `bvm build` implements its source rules in Go. CI checks both source and original BIR against their historical implementations. The compiler writes the chosen edition into the BIR artifact. The same source file can have different historical meanings. B 0.20.1 accepts `unit km = 2 m`, while 0.33 requires the physical SI definition. The archive includes the separate 0.20.1 branch and the pre-merge 0.33 reader (`0.33-claude`). For 0.1 through 0.4, which predate BIR, the builder translates the checked compiler output into the permanent BIR instruction set. The historical readers are bundled with the installation and have recorded source commits and checksums.

## Rules for future changes

- Preserve the default meaning of unmarked source. A change that alters an existing program's acceptance, observable output, contracts or effects belongs to an opt-in source edition. Retain the previous reader.
- Keep existing BIR instructions and execution-rule profiles executable. Lower additive source features to existing instructions where possible. Introduce an explicit new execution profile or format when semantics must change. An engine that cannot interpret an operation must report that before executing the program.
- Run the unchanged historical source and wire fixtures with every engine update. Compare observable results, including errors, with the reference implementation. The integration tests include the historic custom kilometre, an early Float conversion and a modern standalone application.

Unmarked programs keep their previously deployed entry-point behavior. The historical `b build --target bir`, `b build --target native` and `b run --backend native` routes default to the frozen 0.33 reader. The unmarked hosted `b run` and direct `bvm build` in tools 0.37 already supported decimal Money arithmetic. For example, adding 0.1 and 0.2 SEK in a function prints `0.30000000000000004` with the original 0.33 numeric lowering and `0.3` with 0.37. New unmarked seals use the 0.37 native source profile. Original BIR artifacts retain their emitted instructions, including those issued by tools that stamped the same edition on different lowerings. Supply an explicit edition when rebuilding unmarked historical sources for another entry point.

The 0.37 source snapshot contains the compiler, grammar, runtime helpers and bundled host/native sources from the pinned revision. Its own catalog is retained. The nested compressed archives for older editions are omitted, since they are already distributed alongside it and the worker has already selected the requested reader. Reproduce the snapshot using `python scripts/freeze_editions.py` and compare every reconstructed source file to its Git blob using `python scripts/freeze_editions.py --check`.

[Historical source catalog](../b_lang/editions/catalog.json) · [Reproduce the source readers](../scripts/freeze_editions.py) · [Compatibility tests](../tests/test_native_engine.py) · [Replay original programs across editions](../scripts/replay_native_history.py)

## Upgrade a library in an unchanged client

Build a library once under its own source edition. Put its portable BIR next to the client. The client may keep an older edition and the exact source bytes it had before a provider was installed.

```sh
bvm build tests/native_fixtures/editions/library.bee --edition 0.33 --target bir -o tariffs.bir
```

For the [archived-style client](../tests/native_fixtures/editions/client.bee), place this `b.toml` beside the client. Local paths resolve relative to the manifest.

```toml
[language]
edition = "0.20.1"
[libraries]
rates = "tariffs.bir"
[bindings]
price = "rates.tariff"
[compatibility]
examples = "rates.json"
```

In `rates.json`, the consumer specifies what it needs.

```json
{"rates.tariff": [{"args": [0], "output": 0}, {"args": [4], "output": 8}]}
```

`bvm build client.bee -o invoice` validates the types on both sides and checks the consumer's examples before replacing the output. A private helper in the library keeps its own scope and edition. The executable contains the resolved library. A linked BIR archive also carries its consumer examples. To upgrade without source, use `bvm build invoice.bir --library rates=tariffs-v2.bir -o invoice`. The engine rechecks the archived contracts against the replacement before writing. A previously distributed executable keeps its original provider until its owner chooses to relink. New pure clients may call `rates.tariff(4)` directly using `bvm`. For an existing hosted client, `b run client.bee` can combine a manifest binding with its existing external imports.

## Seal forever and survive breaking library upgrades (`b seal`, `b upgrade`, `[adapters]`)

B 0.37 packages the frozen edition, checked BIR v2/v3 artifact, embedded library modules, and consumer behavioral contracts into a single offline-runnable **immortal capsule** (`.bcapsule.json`) — and optionally a zero-dependency native executable (`--native`):

```sh
b seal client.bee -o client.bcapsule.json --native client_bin
b run client.bcapsule.json
```

Once sealed, the capsule continues running identically even if the original library files are deleted or replaced. When a dependency publishes a breaking v2 release (renamed function, swapped/added parameter, unit scale change, VAT policy drift, renamed record field, `Option[T]` return change, or an `enum`/`match` rewrite):

```sh
b upgrade client.bcapsule.json --library rates=tariffs-v2.bir --native client_bin
```

1. **Zero-downtime rollback:** If the breaking v2 violates the client's frozen ABI or behavioral contract examples, `b upgrade` leaves the working capsule and native executable **byte-for-byte untouched** and prints a ready-to-edit pure-B adapter stub.
2. **Checked pure-B compatibility adapter (`0` client bytes edited):** Attach a small pure-B adapter file (either via `--adapter rates_adapter.bee` or declaratively under `[adapters]` in `b.toml`) that calls `upstream.<fn>(...)` and translates back to the legacy ABI and semantics:

```toml
[libraries]
rates = "tariffs-v2.bir"
[adapters]
rates = "rates_adapter.bee"
```

```sh
b upgrade client.bcapsule.json --library rates=tariffs-v2.bir --adapter rates_adapter.bee --native client_bin
```

B compiles the adapter against `tariffs-v2.bir` into a linked BIR v3 module and rechecks the archived consumer contracts before publishing any output. The [compatibility benchmark](../experiments/immortal-compat/README.md) covers 36 historical editions and 10 breaking library changes with no edits to the client.

The capsule is a single file replaced by one rename. With `--native`, B stages the executable too, replaces the capsule first, then replaces the executable. If the executable replacement fails, B restores the previous capsule. Writers coordinate using the adjacent `.lock` file and reject upgrades verified against an obsolete capsule revision. Keep the lock in place while writers are active. Distribute the capsule and its runner. The lock coordinates writers at the build location.

Each path can be read independently during publication. A reader opening both paths between renames, or a process termination between them, can observe two different verified revisions. Rerunning the upgrade with the same `--native` destination brings both files to the requested revision. Use the single capsule output when readers must observe exactly one release identity.

## Check an external provider upgrade

`b qualify app.bee --cases calls.json` records the declared interfaces and outputs of the selected calls beside the program. For example, if the program calls Python's `math.sqrt`, the input file could contain `{"py:math.sqrt": [[0.0], [4.0], [9.0]]}`. The report identifies the operations used by the program that lack examples. Run qualification against a trusted known-good dependency. Calls must be suitable for repeatable execution with JSON inputs and outputs. After an upgrade, `b verify-api app.bee`, `b check app.bee`, `b build app.bee` and `b run app.bee` verify the default lock before proceeding. Verification imports and invokes dependency code. It leaves the application's top-level statements and standard input untouched. A result on an input outside the contract can still change.

Use `b verify-api app.bee --require-examples` as a release preflight to reject
a lock with no example for a statically identified dependency operation,
even if all its existing examples pass. This does not cover untested inputs
or calls made internally by the dependency.

The inputs for one operation are a list of argument lists, `{"int_range": [low, high]}` for every integer in an inclusive range, or `{"grid": [[values of argument 1], [values of argument 2], ...]}` for every combination, at most 10,000 calls. The lock records each result exactly. When the trusted library raises an error for an input, the lock records the error's kind instead: the Python exception class, `ForeignError` for an error or panic from Go, Rust or C#, or `NodeError` for a JavaScript exception. Error messages are not compared. Each call must return within 30 seconds.

With a lock, `b check`, `b build` and `b run` report these diagnostics before the program starts. Each names the locked operation, such as `py:fees.rate`:

| Diagnostic | Meaning |
|---|---|
| `E_API_SIGNATURE: <operation>: ...` | The library no longer defines or exports the operation, or its interface changed so that the locked calls are no longer valid: a new required argument, a changed argument or result type, or a removed optional argument. Added optional arguments are accepted. |
| `E_API_BEHAVIOR: <operation> on <input>: expected <old>, observed <new>` | A recorded input now gives a different result, a result instead of the recorded error, or an error of another kind. |
| `E_API_OBSERVATION: <operation> on <input>: <message>` | The library raises an error, panics or does not return within 30 seconds for an input that had a result. The message ends with the library's error text. | [Measured coverage and controls](../experiments/library-upgrades/RESULTS.md).


For a function with one integer argument, a client can request exhaustive examples over an inclusive interval. For example, `{"py:parking.charge":{"int_range":[0,180]}}` records 181 calls in the existing v1 lock format. Each interval may contain 1 to 10,000 integers. Every call runs against the trusted provider during qualification and again against the candidate during verification. The resulting evidence covers the specified interval and environmental conditions.
