# Running a B program years after it was built

B's compatibility requirement is that a program written for a published source edition can be built again without edits. A program already distributed as an executable should continue to run with the same inputs on a compatible operating system and CPU. For pure B, the distribution can include everything it needs in one file.

## Build once

```sh
b build examples/contracts.bee --target native -o answer
./answer
```

The executable contains the B engine, the checked BIR program and a checksum of the program. It needs no installed B, Python, Node, Go, network, source file or project manifest. On Windows use `-o answer.exe`. Keep a copy of the executable for each deployment platform. Code signing, operating system support and preservation of the file still matter. An external database, service or foreign library has its own lifecycle.

The source compiler uses Python at build time. An explicit `BVM` selects an engine executable. Otherwise the compiler checks whether `bvm` on `PATH` understands this program. If a compatible engine is missing, the compiler can build it from its bundled sources using Go 1.22 or newer. The standalone engine uses the Go standard library and builds with `CGO_ENABLED=0`. Download the matching engine artifact from the [standalone engine builds](https://github.com/Jtensetti/B/actions/workflows/native-engine.yml), or build it locally in `b_lang/nativevm` with `CGO_ENABLED=0 go build -trimpath -o bvm .`. On Unix give a downloaded binary execute permission with `chmod +x bvm`.

## Move the program between platforms

```sh
b build examples/contracts.bee --target bir -o answer.bir
bvm answer.bir
bvm pack answer.bir answer
```

Archive `answer.bir` for execution by a compatible B engine on another operating system or CPU. The engine identifies the BIR wire version and execution rules and checks the operations before running the program. It accepts the original unmarked BIR v1 and v2 files. A newer source feature can run on an older engine when the compiler expresses it through operations and rules that engine implements. A native executable carries its own engine even when the feature requires a newer operation.

`b run FILE --backend native` runs source through this same engine during development. `b run FILE` retains its established Python-hosted path. Here, pure B means B code without a foreign library host. It can still read standard input and write standard output. Programs that call external libraries still use their respective hosts. The standalone build diagnoses a required foreign host.

## Keep the source rules with the project

`b editions` lists the offline source readers that ship with the tools. Unmarked source defaults to the merged B 0.33 rules. Projects from before editions were recorded can select their original rules once, outside the source, in `b.toml` in the project directory or a parent directory.

```toml
[language]
edition = "0.20.1"
```

An explicit `--edition` overrides the project manifest. Portable and native builds always use the frozen reader for the selected edition, including the default. The compiler writes the chosen edition into the BIR artifact. The same source file can have different historical meanings. B 0.20.1 accepts `unit km = 2 m`, while 0.33 requires the physical SI definition. The archive includes the separate 0.20.1 branch and the pre-merge 0.33 reader (`0.33-claude`). For 0.1 through 0.4, which predate BIR, the builder translates the checked compiler output into the permanent BIR instruction set. The historical readers are bundled with the installation and have recorded source commits and checksums.

## Rules for future changes

- Preserve the default meaning of unmarked source. A change that alters an existing program's acceptance, observable output, contracts or effects belongs to an opt-in source edition. Retain the previous reader.
- Keep existing BIR instructions and execution-rule profiles executable. Lower additive source features to existing instructions where possible. Introduce an explicit new execution profile or format when semantics must change. An engine that cannot interpret an operation must report that before executing the program.
- Run the unchanged historical source and wire fixtures with every engine update. Compare observable results, including errors, with the reference implementation. The integration tests include the historic custom kilometre, an early Float conversion and a modern standalone application.

[Historical source catalog](../b_lang/editions/catalog.json) · [Reproduce the source readers](../scripts/freeze_editions.py) · [Compatibility tests](../tests/test_native_engine.py) · [Replay original programs across editions](../scripts/replay_native_history.py)
