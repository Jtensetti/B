# Running and preserving Bee Preview projects

The `bee` executable compiles source with [a Bee program](../../bootstrap/compiler.bee).
The first build uses a seed. A separate driver carries the Bee compiler
and its execution engine. The driver has no linked Go source parser or
source type checker. Its VM, file handling, module linker and archive code
still use Go. The hosted `b` and historical `bvm` interfaces remain available.

## Install from a trusted checkout

These commands target a Unix shell from the repository root. Start in a
new output directory. The checks use Python 3.11+ as a test driver. Running
the resulting compiler does not need Python, a system Go toolchain or Node.

```sh
mkdir build
(cd b_lang/nativevm && CGO_ENABLED=0 go build -trimpath -o ../../build/bvm .)
(cd b_lang/nativevm && CGO_ENABLED=0 go build -trimpath -tags bee_toolchain_v2 -ldflags '-s -w' -o ../../build/bee-runner .)
build/bvm build bootstrap/compiler.bee --edition 0.39-preview --target hive -o build/compiler.hive
python3 -I experiments/toolchain/verify.py --engine build/bvm --runner build/bee-runner --compiler build/compiler.hive --out build
build/bee rebuild bootstrap/compiler.bee -o build/bee-next
cmp build/bee build/bee-next
```

The verifier installs from SHA-256-pinned inputs, rebuilds twice, changes
the compiler source to test that the new behavior is real, exercises a
broken compiler, restores a complete executable snapshot and tests each
generation on an application. Use only a trusted compiler source with
`rebuild`. This operation executes the new compiler before publishing it.
It cannot bootstrap a new VM from source.

## Link the compiler before signing

The development build above appends a replaceable compiler to the runner.
This changes previously signed executable bytes. For distribution, embed
the approved compiler before linking. Read the expected hash from a trusted
build record. For a local test, use the toolchain receipt from the preceding
commands.

```sh
pin=$(python3 -I -c 'import json; print(json.load(open("build/toolchain.json"))["compiler_hive_sha256"])')
python3 -I packaging/link_bee.py --compiler build/compiler.hive --expect-sha256 "$pin" -o build/linked-bee
build/linked-bee --version
```

The linked executable is a single file. Its Preview compiler is inside
the signed image on macOS, with a local ad hoc signature and no Apple
notarization. The build checks the signature, removes the staged compiler
and tests successful compilation and error reporting with an empty PATH.
Use `freeze` to capture a project with this exact tool. The development
footer format is still used for `rebuild` and `build --target native`.
These local outputs do not inherit platform signatures. Rebuilding the
linked tool from source with `rebuild` creates a development binary with
an appended compiler. Use the linking command for a new release. The
footer-based snapshot recovery test above applies to development builds.

## Work with Bee

```sh
build/bee check --json bootstrap/quote.bee
printf '3,5\n7,2\n' | build/bee run bootstrap/quote.bee
build/bee build bootstrap/quote.bee --target hive -o build/quote.hive
build/bee verify build/quote.hive
printf '3,5\n7,2\n' | build/bee run build/quote.hive
```

Both runs print `[69,45]` and then `114`. Compiler rejections from
`check --json` give an error code, file and one-based source line on stdout
and exit 1. Host or archive errors can instead include a message.
Unmarked source defaults to 0.39-preview under this command. Editions
pinned by b.toml still apply. The original seed keeps its historical default.
Local imports support independent function modules. Use `--library m=path.comb`
or the libraries table in b.toml for typed external Combs. The new interface
currently covers scalar, list, dictionary and option signatures. Record and
enum imports, adapter packages, hosted code and web targets still need other
parts of the toolchain. Consult the [language boundaries](../../bootstrap/README.md).

## Preserve a project before it changes

```sh
build/bee freeze bootstrap/quote.bee -o build/project.hive
pin=$(shasum -a 256 build/project.hive | cut -d' ' -f1)
build/bee verify --expect-sha256 "$pin" build/project.hive
printf '3,5\n7,2\n' | build/bee run --expect-sha256 "$pin" build/project.hive
build/bee thaw --expect-sha256 "$pin" build/project.hive -o build/recovered.zip
```

Keep the trusted pin separately when delivering the archive. The portable
entry point is a validated Comb. It runs with a compatible engine.
`thaw` restores data into a new ZIP with a SHA-256 receipt, without starting
an archived tool. The rebuild directory contains these parts.

| File | Meaning |
| --- | --- |
| src/ | Exact source, local imports, project-relative Comb libraries, consumer examples and b.toml used at the build. An unmarked project gets an explicit default manifest in the archive. |
| plan.json | Entry source, edition, platform, tool path and expected product hash. |
| program.comb | The portable program that Hive runs. |
| bin/bee or bin/bee.exe | Exact compiler and VM of the producing machine, stored as data. |

The nearest b.toml sets the project root. With no manifest the source
directory is the root. Use project-relative paths and portable file names.
The capture refuses links within the project, paths outside it, unsupported
foreign API locks, native providers and unsupported adapters. The ZIP
recovery limits are 2,048 files and 512 MiB. Capture includes full selected
files, including comments and any sensitive values they contain. Review the
inputs before sharing. The mechanism does not scan for secrets.

After verifying provenance and deciding the archived tool is still
trusted, the following commands demonstrate the complete cycle on a
compatible Mac or Linux host. The bootstrap example has no imported modules.

```sh
unzip -q build/recovered.zip -d build/restored
(cd build/restored && shasum -a 256 -c BEE-RECOVERY.sha256)
(cd build/restored/rebuild && chmod u+x bin/bee && bin/bee freeze src/quote.bee -o again.hive)
cmp build/project.hive build/restored/rebuild/again.hive
```

The [integration trial](freeze.py) also removes the original project,
uses a nested module, a linked provider and consumer cases, adds an
incompatible ancestor manifest and checks the rebuilt bytes. Build-time
capture cannot recover edits made earlier or freeze the operating system,
credentials, external services or future inputs. The build reads inputs
once, then checks them again before publication. This does not provide
an atomic filesystem snapshot under adversarial concurrent modification.

When a component has been withdrawn, use a current engine and the
[renewal path](../../docs/hive-renewal.md) with approved behavior cases.
The caller still supplies a patched candidate, trust decisions and withdrawal
hashes. Restoring an old executable can reintroduce the old defect.

## Evidence and open work

* [All 432 tracked sources](COVERAGE.md) and [the other build workflows](cross-workflows.md)
* [Independent first submissions](clients/contract.md) and [invoice measurements](COMPETITION.md)
* [Allocation changes and slower cases](../../docs/runtime-cost.md)
* [npm](../../docs/npm-coverage.md), [Python extension modules](../../docs/interop-extension.md) and [Pollen](../../design/pollen/README.md)
* [Product goals](GOAL.md) and [longer-term criteria](../../docs/vision.md)
