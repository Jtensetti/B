# What Bee 0.38 can deliver

| Question | Current answer |
| --- | --- |
| Is Bee its own language? | Yes. Bee defines its own syntax, static semantics and intermediate representation, Comb. The standalone `bvm` has its own source compiler and execution engine, both implemented in Go. Users of supported pure Bee programs do not need Go, Python or Node to compile or run them. The bundled reference and foreign-library tools are implemented separately. |
| Can Bee compile itself? | The [bootstrap compiler](../bootstrap/README.md) compiles its own source and a typed subset of Preview. Its lexer, parser, type checks and Comb writer are in Bee. The main front end and runtime in `bvm` are still in Go. |
| Is Bee statically typed? | Yes for the checked core. Types may be inferred; `Any` and foreign code have dynamic boundaries. Strict hosted checking rejects unresolved warnings, not every possible runtime failure. The two compiler frontends are not yet interchangeable for every pure program. |
| Does Bee support other languages? | It interoperates with supported functions from Python, Node/npm, Go, Rust and .NET. It does not import arbitrary code from every language. In most foreign calls the code runs with its original runtime. See [interop](interop.md) for what each adapter accepts. |
| What does Hive freeze? | It preserves the checked program plus files and runtimes captured by supported builders. A matching `bvm` can verify and execute a delivery with no original project or toolchains. Hosted targets still need a compatible OS ABI; multiple platform builds can share one Hive. The package does not preserve RAM, network services, external data stores or devices. See [Hive builds and verification](bpack.md). |
| Is there a Bee design language? | Bee Pollen is a reusable reference theme and interactive gallery written in Bee; it uses Bee's web target. It is not a mandatory skin for every Bee app. |

## Development checks

A standalone Linux x86-64 binary compiled and ran pure Bee and an archived
Comb with no Python, Node, or Go visible to the process. The package smoke
test seals a Python + npm program, removes the original project, runs beside
conflicting local packages, and checks cold, warm and rebuilt caches. The
Linux CI version also exercises pure and mixed archives with no network in
Docker. Separately, the registered package series 8 passed 54/54 offline runs
across six targets after replacing the original dependencies. These are
specific cases, not a promise that an arbitrary application works offline.

With `bvm pack program.hive program`, a pure Bee Hive becomes one native
executable for the current platform, without the original source. This includes
compact files and older ZIP Hives with one portable Comb and no extra files or
external requirements.
Both `b build` and `bvm build` accept `--target hive --self-contained` to
build the executable directly, without writing a separate archive.

Run `bvm verify --expect-sha256 HEX program.hive` to check the archive
against a separately saved, trusted hash as well as its internal payloads.
To inspect or verify a standalone Bee executable without starting it, pass
`--standalone` immediately after the command. Inspection describes the embedded
payload; an expected hash covers the entire executable.

## Known compiler differences

The frozen 0.38 frontends disagree on some pure sources outside the replay
corpus. For example, the standalone checker accepts
`let out: Int = round_number(17, -1)` whereas the reference rejects the
Float-to-Int assignment. The reference can infer the result of
`print read_json("[2,3]")`, while the standalone compiler currently needs a
target type. Reproduce with `b check app.bee --strict --edition 0.38` and
`bvm check app.bee --edition 0.38`. Do not change the checked meaning of
frozen source to close this gap. Agree on the rules in a future edition and
compare the two frontends on both positive and negative conformance cases.

Opt in with `--edition 0.39-preview` to check two-argument `round_number` consistently: an Int input produces an exact Int, ties to even. This does not change 0.38 or the default.
The preview also lets the standalone compiler read JSON without an explicit target, matching the reference checker. A typed target still checks the decoded value.
In the preview reference and native runtimes, `show_decimals` accepts precision from 0 to 4096. Existing compiled deliveries retain their behavior.

The [six-condition ledger](../experiments/permanence/GOAL.md) is the source
of record for the broader claim. Cost, independent blind validation and
comparative maintenance effort are not qualified by these engineering checks.
