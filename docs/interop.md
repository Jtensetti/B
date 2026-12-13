# Cross-language interoperability in B

B's value proposition is reuse of existing software. The linked libraries execute in their respective runtimes. Foreign signatures describe expected values, and the adapters check values at their boundaries.

## Choose the boundary

| Target | What runs |
| --- | --- |
| Hosted `b run` | Python (`py:`), Node/npm (`js:`; synchronous by default, native Promise results in Preview), Go (`go:`), local Rust (`rust:`), curated Rust (`rs:`), curated .NET (`net:`), and local C# (`cs:`), within the limits below. |
| Sealed `--target hive` | Ships supported dependencies with their original runtimes. For npm, hosted and [Node-only](#nodejs-and-npm-b-012) 0.39 Preview accept native Promise results; frozen Node-only editions remain synchronous. |
| Standalone `bvm` | Pure Bee and supported linked Comb (BIR). The standalone source reader does not import foreign hosts. |
| `--target js` / `--target web` | The JavaScript target supports direct npm calls. The web target emits standalone HTML, CSS and JavaScript for supported Bee UI and does not import external hosts. |
| Compiled libraries with a C ABI | [Direct native providers](#native-providers-from-the-bee-cli) on glibc Linux x86-64/ARM64; `b bind-c` generates a Python-backed provider. |
| Java libraries | [`b bind-jvm`](#java-libraries-jvm) builds typed providers; supported Linux Hives can ship the JRE. |
| Not implemented | Direct shell-command and WebAssembly component adapters. Wrapping them does not make them statically verified. |

### Linux release checks for 0.39 Preview

Run [the Linux checks](../scripts/verify_release_linux.sh) on a glibc builder.
These are the specific bindings exercised by the [transfer and catalog tests](../tests/test_release_interop.py)
and [release record test](../tests/test_release_managed.py). A passing row covers its named calls only.

| Ecosystem | Library and checked failure | Execution inside Hive |
| --- | --- | --- |
| C | zlib `crc32_z`, out-of-range byte | Direct C ABI in the Bee engine |
| C++ | `std::count`, invalid padding and out-of-range byte | Direct through a compiled C export |
| Zig | `std.hash.Crc32`, mismatched checksum and out-of-range byte | Direct through a compiled C export |
| Go | `net/url.QueryUnescape`, malformed escapes and invalid UTF-8 | Bundled Go worker |
| Python | `json.loads`, malformed JSON and wrong element type | Bundled Python |
| npm | `semver` 7.8.5, invalid and incompatible versions | Bundled Node worker |
| Rust | `semver` 1.0.26, invalid version | Bundled Rust worker via a local crate |
| .NET | `Regex.IsMatch`, malformed pattern | Bundled .NET runtime |
| Java | Commons Codec 1.18.0 `Hex.decodeHex`, invalid hex | Python binding, JPype and bundled JRE |

The [catalog resolver](../experiments/node-interop/resolve.bee) passes a query value through Go,
Python and npm. Its malformed UTF-8 case must stop at Go before JSON can substitute a replacement
character. Hosted programs use packaged Python. Arbitrary C++ or Zig source imports, JVM bytecode
in the Bee engine and general package compatibility are outside these checks.

### Native providers from the Bee CLI

On a supported Linux build machine with Go and a C compiler:

```sh
b check app.bee --native-provider alias=provider.json
b build app.bee --target hive --native-provider alias=provider.json -o app.hive
```

Repeat `--native-provider` to combine libraries; add `--self-contained` and
use `-o app` for direct delivery. No Go or C compiler is needed to run it.

A native provider can declare `"assets": [{"path": "config/data.bin", "sha256": "<lowercase SHA-256>"}]`.
Hive verifies and seals those regular files under
`$BPACK_ROOT/native-assets/ALIAS/`. Paths are relative to the provider manifest.
Native examples, including baseline checks, read captured assets from a private
copy per example. Asset-dependent examples run serially.
Use `--storage compact` to compress native Hive payloads. Their checksums and
the embedded engine are unchanged; pin the new archive's own SHA-256.
The default `fast-start` stores payloads uncompressed.
For a declared `i64` provider function, zero to two Bee `Int` arguments cross
as signed 64-bit values, without conversion through floating point.
Arguments outside that range are rejected before the call.
New native providers in Bee Preview also reject non-finite `Float` results.
Native provider commands check types but reject `--strict` until the native
compiler can also check unresolved assertions and contracts.
`i32_two_bytes` passes two equal-length read-only byte lists to a C
function taking two pointers and a shared size. Both lists are checked.

Constant native integer arguments that cannot fit the declared C ABI are
rejected before delivery. Values supplied at runtime are checked at each call.

With `--native-examples examples.bee`, check or build first runs explicit
consumer examples against the exact captured libraries, not the main
program. For example, put `example alias.hypot(3.0, 4.0) == 5.0` in the
file. Arguments may be numeric or Text literals, or literal byte lists such
as `[0, 128, 255]` for `u64_bytes`. Expected results are numeric, with optional
`within` tolerance, or exact Text literals for Text-returning providers.
A failed example leaves any existing output untouched. This opt-in executes
trusted native code with your permissions; it is not a sandbox or a proof.
Examples run in order by default. Use `--native-example-jobs 4` only if
the examples are independent and do not depend on shared state.

To test a replacement against a trusted existing Hive or standalone app,
use `b check app.bee --native-provider alias=provider.json --native-baseline OLD`
without publishing a Hive. Add `--native-baseline-sha256 HEX` to pin the old
delivery. To publish, build with `--native-baseline OLD -o NEW`; the build
runs the same checks again.
Bee replays the sealed examples against the new provider, requires identical
app source (including imported Bee files), and never overwrites an existing output. For an older artifact
without sealed examples, first seal the trusted old library with
`--native-examples`. Changing the examples means creating a new baseline.
Use `bvm inspect-native-contract FILE` to see the sealed examples and app
fingerprint without running the app or needing its target's libraries. Add
`--expect-sha256 HEX` before the filename to require the saved artifact receipt
before displaying that contract.
To compare two saved contracts without running either artifact, use
`bvm diff-native-contract --expect-before-sha256 HEX --expect-after-sha256 HEX OLD NEW`.
For automation, add `--require-same` before the receipt flags: exit 0 means
match, 3 means the sealed inputs changed, and 1 means the comparison failed.
The JSON report is unchanged. A match does not prove equivalent provider behavior.
Add `--target linux/amd64` or `--target linux/arm64` to compare that platform
in two receipt-pinned executable Hives without exporting them. Other targets
are not compared.
Add `--show-example-lines` to see added and removed sealed lines, without
extracting either application. The comparison still checks exact contract bytes.

Before promoting a trusted native build, run
`bvm check-hive-stdio OLD_SHA=OLD NEW_SHA=NEW CASES_SHA=CASES.json`.
Both exact artifacts must match every [approved case](bpack.md#build-and-run),
including expected Bee errors. The command checks up to eight cases without replacing
either artifact. On Linux and macOS, a timeout also stops ordinary child processes
in the case's process group. It executes the programs with your permissions,
not in a sandbox.

### Direct native Hive (opt-in)

On compatible glibc Linux (amd64 or arm64), unpack the matching
`bee-native-linux-*` artifact from a successful GitHub Actions run and put
`bvm-native` on PATH. The ordinary `b check` and `b build --target hive`
commands accept `--native-provider alias=provider.json` without Go or a C
compiler installed. Or run
`bvm-native build-native-hive app.bee -o app.hive --provider alias=provider.json`
directly. To build the engine yourself, use `-tags bee_native_cabi` and cgo.
Repeat `--provider` for several libraries. The standalone command uses
`--examples` and `--baseline` for native checks and replacements. The [smoke test](../packaging/native_abi_smoke.sh)
shows the manifest and a two-library client. A normal `bvm run app.hive` on
a compatible recipient runs the bundled engine without Python or workers. Add
`--self-contained -o app` instead to ship a single executable that includes
the starter and can run without a separate `bvm` installation.

The basic signatures are trusted C functions with one or two homogeneous
`i32` or `f64` arguments and the same result type, or no arguments and a C
`unsigned long` result (`u64` here). Mixed `f64_f64_i32` and
`f64_i32_f64` signatures bind `(Float, Int) -> Float` and
`(Int, Float) -> Float`, with the Int checked against C's 32-bit range.
The `u64_text` signature also binds
C `unsigned long(unsigned long, const unsigned char *, size_t)` as Bee
`(Int, Text) -> Int`. The library may read the UTF-8 bytes during the
call, but must not write or retain their address. Use `u64_bytes` for the
same ABI with `(Int, List[Int]) -> Int`: Bee checks every value is 0–255 and
passes the exact bytes without UTF-8 conversion. Empty buffers have length
zero and are not null. For a seed-last C function
`uint64_t(const void *, size_t, uint64_t)`, use `u64_seed_last_bytes` with
the same Bee argument order `(seed, bytes)`. Use `size_bytes` for `size_t(const void *, size_t)`
as Bee `(List[Int]) -> Int`, for example zstd's frame-size query.
Use `i32_cstr` for `int32_t(const char *)`, as Bee `(Text) -> Int`. Bee
passes a temporary NUL-terminated UTF-8 copy and rejects any embedded NUL. The
library must not modify or retain the pointer.
Use `text_cstr0` for `const char *(void)`, as Bee `() -> Text`. The library
keeps ownership of an immutable NUL-terminated string; Bee copies at most
4,096 UTF-8 bytes and rejects null, oversized or malformed results.
Export names are checked but the manifest must match
the real calling convention. Declare private
dynamic dependencies and their licenses in the manifest; Bee checks the
recursive SONAME graph and loads its pinned files in a separate glibc
namespace. Custom loader paths, cycles, implicit private dependencies,
and back-references to symbols in libraries loaded later are rejected. This still requires the system ABI and isn't a sandbox.

Instead of enumerating files in `dependencies`, set `dependency_dir` to a
local folder of pinned shared libraries. In `dependency_licenses`, map each
private SONAME (for example `libstdc++.so.6`) to its license filename in
that folder. Bee walks the dependency graph without searching the host.

### What strict checks

`b check --strict` rejects static errors and unresolved compiler warnings, such as a dynamic Python call without a signature. A known signature gives the checker arity and type information, and boundary guards validate supported values at runtime. A declaration or metadata file is an assumption about the library: a call may still fail if the export is absent, its implementation returns the wrong shape or its behavior changes. For example, a nonexistent npm export with an explicit signature can pass strict checking. API locks and examples can detect drift in recorded cases; they do not prove general behavior. `--require-proofs` separately rejects reported obligations still needing a static proof. None of these modes isolates imported code from the caller’s OS permissions.

## Python metadata discovery

For `use py:package.module as alias`, the compiler resolves the module and searches for an adjacent `.pyi` stub. If none is present, it reads the `.py` module source. It parses this text with Python's AST library. Discovery handles a subset of function signatures, supported methods and named re-exports (not wildcard exports).

Supported annotations include scalar types and subsets of lists, mappings, nullable unions and overloads (see below). Positional arguments and trailing defaults work. Unsupported signatures, including those with variadic parameters or types the compiler cannot map, are not guessed.

```b
use py:b_examples.demo_lib as tools
let score: Float = tools.clamp(12.0, 0.0, 10.0)
```

`b inspect py:b_examples.demo_lib --json` shows each discovered function, its signature and the source (`pyi` or `py`). When a typed function is called, `b check --json` records an assumed foreign signature. A known function that receives a wrong B type fails before execution; actual arguments and return values are also checked at the boundary.

**Threat and correctness model:** extracting signatures does not execute the target module or evaluate annotation expressions. B follows package search locations without running filesystem package initializers. The Python environment's import finders and path hooks remain trusted. `b run` imports and runs library code, which can perform arbitrary I/O. The Python parser, filesystem and package installation are trusted in this prototype; no sandbox is provided. Stubs can be inaccurate or malicious. Type guards cannot detect incorrect results with the correct types. Signature discovery is not behavioral verification.

## Explicit foreign declarations

```b
use py:statistics as stats
foreign stats.median(List[Float]) -> Float
print stats.median([1.0, 3.0, 7.0])
```

Use when automatic discovery cannot represent the signature. Explicit declarations describe the B boundary but are **trusted claims made by the author**, checked only for type compatibility at runtime. A declaration cannot override a known built-in or auto-discovered signature.

## Go, Rust and C# (B 0.30)

In the opt-in `0.39-preview`, typed Go calls transport `[]byte` and
`[]uint8` as `List[Int]` of 0–255, including within returned collections.
Named byte-slice arguments and returns such as Go's `net.IP` use the same list representation.

The hosted Preview reader also accepts multiple Go value results. A single
result keeps its previous type. Two or more form a record with zero-based
fields in Go return order, including when Go omits the names.

```b
use go:"strings" as words
use go:"net" as network
foreign network.SplitHostPort(Text) -> Option[Record[v0[Text], v1[Text]]] on error
let parts = words.Cut("äpple:40", ":")
let before: Text = parts.v0
let after: Text = parts.v1
let found: Bool = parts.v2
print before
print after
print found
print write_typed_json(network.SplitHostPort("[::1]:8042"))
```

A trailing Go `error` stays outside the record. Failure discards partial
results before conversion and stops execution unless the caller explicitly
maps the error to `none`. The declared inner signature must match discovery.
An `on error` clause cannot create an absent Go function in Preview. Every
value position must be representable. Non-final errors remain unsupported.
Values cross a process boundary by copy. An ordinary call
does not transfer changes to argument buffers back to Bee. The frozen
0.38 reader keeps its original rules.

### Variadic functions and aliases

For a generated Go binding, pass the final `...T` as one list of `T`.
Bee checks a fixed number of arguments. The generated worker expands the
last list at the Go call site. An empty list passes a non-nil empty slice.
This form also works with `outputs`. It requires a supported element type,
so `...any` still has no inferred signature. Existing catalog entries keep
their signatures, including the two-text form of `path.Join`.

```b
use go:"net/url" as url
use go:"path" as paths
print url.JoinPath("https://example.org/a/", ["old", "..", "book"])
print paths.Join("docs", "kept")
print paths.outputs.Join(["docs", "one", "two"]).v0
```

The reader resolves true Go aliases, including private names nested in
supported containers, fixed arrays and scalar pointers. A declaration
such as `type Label = string` preserves the underlying identity. A new
defined type such as `type Label string` still needs its own mapping.

### Distinguishing missing and empty results

Use the `nullable` view when an ordinary Go result contains a slice or
map that can be nil. Every value gets a field, including a single `v0`.
A nil collection becomes `none`. An empty collection remains present.

```b
use go:"bytes" as octets
let missing = octets.nullable.Cut([65, 66], [58])
let empty = octets.nullable.Cut([65, 58], [58])
let suffix: Option[List[Int]] = missing.v1
print write_typed_json(suffix)
print write_typed_json(empty.v1)
```

These print `null` and `[]`. For `[][]byte` the field type is
`Option[List[Option[List[Int]]]]`. A fixed array itself cannot be nil.
A successful record with `v0 = none` is distinct from a failed call
mapped to `none` by an outer `on error`. The [Go tests](../tests/test_go_nullable_preview.py)
exercise the distinction. The view changes result types only. Input
collections, special HTTP and URL map contracts and ordinary result
guards keep their previous rules. The two views cannot be chained.

### Reading Go output buffers in Preview

Use `outputs` to receive the state of supported slices, maps and scalar
pointers after one call. The result always has an `aN` field for each
such argument at its zero-based position. Value results keep their `vN`
positions, even when there is just one. This also exposes procedures with
no value result, including procedures with only a trailing error.

```b
use go:"encoding/ascii85" as ascii85
use go:"sort" as order
let buffer = [1, 2, 3, 4]
let result = ascii85.outputs.Decode(buffer, [122], true)
print write_typed_json(result.a0)
print result.v0
print result.v1
print write_typed_json(buffer)
let ranked = order.outputs.Ints([5, 1, 4])
print write_typed_json(ranked.a0)
```

The decoded bytes are four zeros. The counts are 4 and 1, the original
buffer still contains 1 through 4, and the final output is `[1, 4, 5]`.
Go receives independent copies of arguments. Equal arguments do not
alias, a fixed array is passed by value, and a callee cannot replace
the caller's slice header. Post-call snapshots convey no pointer identity
or subsequent asynchronous changes. Nil lists and maps still fail Bee's
ordinary type guards. A Go error suppresses all partial values.

A Preview Hive keeps the statically referenced generated methods. If a
package reference escapes static analysis, packaging retains its full
workers. Eligible standard packages operating on values can share a Go
worker. Dispatch includes the package path, so `bytes.Cut` and
`strings.Cut` remain distinct. Local modules and process-dependent APIs
keep their own generated workers. The smaller sealed workers omit Go
debug sections. These choices do not sandbox foreign code.

### A Go-only Hive without a packaged Python interpreter

For direct, fully typed calls, the Preview compiler can seal a dedicated
Bee VM and the selected Go workers. The build uses Python and Go on
Linux or macOS. PyInstaller is unnecessary for this path. A recipient
needs BVM and a matching platform.

```sh
b build app.bee --edition 0.39-preview --target hive --go-native -o app.hive
bvm run app.hive
```

The option forces strict checking. The runner validates the import, worker
route, function, arity, argument and result guards before the archive is
published. It supports positional fields, both result views, typed
variadic arguments and trailing Go errors. It starts workers on demand. Ordinary BIR loading
still rejects foreign operations. The option rejects mixed backends,
module aliases that escape into variables, multiple imports of one package,
linked modules, unsupported types and unrecognized operations. There is no
retry with another engine after the program starts.

### Linking standard Go operations directly into a Hive

Use `--go-linked` for direct, checked standard-library calls when the
whole program fits the supported set. Choose one Go build mode.

```sh
b build experiments/toolchain/go_results/collections.bee --edition 0.39-preview \
  --target hive --go-linked -o collections.hive
printf '%s' '[{"raw":[65,58],"sep":[58],"count":2,"path":["ö"]}]' | bvm run collections.hive
```

The runner links only selected Go functions from the
[package list](../b_lang/bpack_host_build.py) and
[five URL operations](../b_lang/bpack_go_linked.py). The builder checks
real signatures using the local SDK. A temporary Go build overlay embeds
the function table without modifying the installed VM. The archive has
one executable plus BIR and a route manifest. A separate compatible BVM
checks and launches it. Python and the Go build tools are only required
on the build machine.

The direct interface accepts supported integer widths, booleans, strings,
slices of those types, nested slices and a final Go error. The same
`nullable`, `outputs` and typed variadic forms are available. Arguments
cross by copy. The builder rejects catalog substitutions, local modules,
dynamic calls, floats, pointers, maps, fixed arrays and other packages.
Use `--go-native` when you need its wider support. A rejected build does
not retry under a different mode.

Linked functions run in the VM process. They share its memory and resource
limits. A recovered Go panic becomes a call error. A fatal runtime failure
can stop the whole program. Both modes require trusted code. See the
[paired comparison](../experiments/toolchain/go_results/README.md#direct-link-comparison).

### Checking a replacement

To migrate an existing approved workflow, use its trusted receipt and the
same cases. The new output path must be unused. A mismatch prevents
publication of the candidate. A receipt covers only its listed cases.

```sh
b build app.bee --edition 0.39-preview --target hive --go-native \
  --workflow-cases cases.json --workflow-baseline old.hive old-receipt.json \
  --print-workflow-receipt -o native.hive
```

[Workload, reproduction commands and full measurements](../experiments/toolchain/go_results/README.md)





```b
use go:"strings" as s
use go:"./geo" as geo
use rust:"./pricing" as p
foreign geo.Zone(Text) -> Option[Int] on error
print s.Repeat("ab", 3)
print p.discounted(200.0, 15)
```

B reads a Go package with Go's own type checker (`go/types`), and a Rust crate's `src/lib.rs` with Rust's own parser (`syn`). Every exported, non-generic function whose types B can represent becomes a typed B function. The others are left out, and calling one is a compile error. B never invents a signature.

| Go | Rust | B |
| --- | --- | --- |
| `int`, `int64`, other integers | `i64`, `usize`, other integers | `Int` |
| `float64`, `float32` | `f64`, `f32` | `Float` |
| `string` | `String`, `&str` | `Text` |
| `bool` | `bool` | `Bool` |
| `[]T` | `Vec<T>`, `&[T]` | `List[T]` |
| `map[string]T` | `HashMap<String, T>` | `Dict[Text, T]` |
| | `Option<T>` | `Option[T]` |
| `(T, error)` | `Result<T, E>` | `T`, which stops the program on an error, or `Option[T]` with `on error` |

- **Go:** standard library packages by import path, and local modules (a directory with `go.mod`) by a path relative to the program. Hosts are built offline (`GOPROXY=off`). In the preview a local provider can use explicit local-directory `replace` directives in its own go.mod, including version-specific ones. Changes to Go sources or files selected by `go:embed` invalidate the cached host. The live host and 0.39 preview map top-level fixed arrays such as SHA-256’s `[32]byte` to `List[Int]`, checking the exact length for array arguments. Preview maps pointers to supported scalar values, such as `*int64` and `*string`, to `Option[T]`. A nil pointer becomes `none`; pointer identity and mutations are not shared across the host boundary. Top-level standard-library `time.Time` arguments and results cross as RFC 3339 text with nanoseconds and a minute-precision UTC offset. Unrepresentable offsets fail instead of shifting the instant; Go location names and monotonic readings are not transported.
  In Preview, Go `net/url.Values`, `net/textproto.MIMEHeader`, and `net/http.Header` use `Dict[Text, List[Text]]`. Value order is preserved and invalid UTF-8 is rejected. MIME and HTTP headers with nil maps or value lists are rejected rather than changed to empty values.
  Unix Preview Hive builds omit local checkout paths from generated Go host metadata; other bundled files can still vary between builds.
- **Rust:** local crates only, written as a path. The first build fetches `serde_json` from crates.io. Methods, structs, traits and modules other than `lib.rs` are not read yet.
- **C#:** `use cs:"./Tax" as tax` builds a local project (a directory with one `.csproj`) and reads the public static methods of its public static classes by .NET reflection, called as `tax.Vat.Rate("SE")`. In the live host and 0.39 preview, use a qualified class name such as `tax.Invoice.Vat.Rate("SE")` when short method names collide. Overloaded, generic and `out`/`ref` methods are left out. `int`/`long` map to `Int`, and the live host and Preview also map `BigInteger` to exact Bee `Int`; `double`/`decimal` to `Float`, `T[]` and `List<T>` to `List[T]`, `Dictionary<string, T>` to `Dict[Text, T]` and `T?` to `Option[T]`. The live host and 0.39 preview use numeric `List[Int]` values from 0 to 255 for `byte[]`, not base64. An exception stops the program, or gives none with `on error`. The live host and 0.39 preview can resolve managed dependencies and localized resources of the project. Pin NuGet versions and use locked restore for repeatable builds. The older `net:` binding to `System.Math` and `Regex` stays as it was.
- **The border:** calls cross a JSON-lines process boundary to a host that B generates for the package. B builds it once with the relative's own toolchain and caches it by content hash. Results are checked against the B type at runtime, and units at the border work as for Python (`foreign geo.HaversineKm(Float, Float, Float, Float) -> Length[km]`).

Literal C# project references also invalidate the provider build cache when their source changes.
In Preview, C# `DateTimeOffset` crosses as round-trip `Text`, with seven fractional digits and a numeric offset (for example `2026-03-29T01:59:59.9999999+05:45`).
C# `TimeOnly` crosses as `Text` with no date or time-zone offset.
The live host and Preview also map C# `sbyte`, `ushort`, `uint` and `ulong` to exact Bee `Int`; out-of-range arguments fail before the method is called.

## A call that can fail

```b
use py:tariff as tariff
foreign tariff.zone(Text) -> Option[Int] on KeyError
let zones = [tariff.zone(c) ?? 0 for c in countries]
```

B has no `try`. A foreign function that raises an exception for some inputs is declared with the exceptions it may raise and an `Option` result, and the call gives `none` when one of them is raised. Exceptions are matched by class name along their hierarchy, so `on LookupError` also catches `KeyError`, and a library's own exception class needs no import. Any other exception still stops the program. The declaration restates the signature B read from the library: the parameters and the type inside the `Option` must match it. It works for Python only. npm and .NET errors are not mapped yet.

## .NET reflection and a permitted transport

The .NET 10 host has a narrow allowlist of static functions. `B.NetHost --describe` enumerates **real CLR metadata via reflection** and returns their transport-compatible B signatures. The generated [`net-signatures.json`](../b_lang/net-signatures.json) is tracked in Git and used for static checks without starting .NET. CI verifies that its contents match current reflection output.

- `System.Math`: `Sqrt`, `Pow`, `Abs`, `Min`, `Max` with `Float` arguments and results.
- `System.Text.RegularExpressions.Regex`: `IsMatch(Text, Text) -> Bool`; the host uses a 250 ms matching timeout.
- Calls cross a JSON-lines process boundary. Complex CLR objects, generics, callbacks and zero-copy buffers are not supported.
- Reflection is used only to describe **allowed** methods, never to authorize an arbitrary method at runtime.
- Live introspection: `b inspect net:System.Math --live`. Metadata drift check: `b inspect net:System.Math --verify`.

## Node.js and npm (B 0.12)

With `--edition 0.39-preview`, the hosted bridge can also load packages with
an import-only ES module entry on Node versions with `registerHooks`.
Hosted preview calls can also await a native Node Promise from a named export.
Declare the fulfilled value type; rejection and the existing call timeout still
fail the call. Existing sealed Hives are unchanged. Newly built Node-only
Preview Hives also accept native Promise results. Preview awaits initialization of explicit ESM
entries resolved by either route, without switching a package’s require condition.


`use js:"node:path/posix" as path` gives B six static signatures for POSIX path operations. `use js:semver as versions` provides typed signatures for 21 functions: `satisfies`, `compare`, `valid`, `maxSatisfying`, `minSatisfying`, `clean`, `validRange`, `prerelease`, `gt`, `gte`, `lt`, `lte`, `eq`, `major`, `minor`, `patch`, `sort`, `rsort`, `diff`, `inc` and `intersects`. `use js:"fastest-levenshtein" as words` provides `distance` and `closest`. At execution B checks that the installed semver package is version 7. Inspect the catalog with `b inspect js:semver --json`. The catalog is available during compilation without starting Node or loading npm code.

For a different installed package, quote scoped or hyphenated names and declare the named export to be called:

```bee
use js:"fastest-levenshtein" as words
foreign words.closest(Text, List[Text]) -> Text
print words.closest("Trellebog", ["Trelleborg", "Lund", "Malmö"])
```

The Node process resolves packages from the B source's directory on `b run`. A generated Python file resolves from its own directory at execution. Calls within one execution share module state. Each JSON-compatible value is copied across the boundary. Supported B types are `Text`, `Bool`, safe `Int`, finite `Float` and supported nested `Option`, `List` and string-keyed `Dict` values. JavaScript safe integers run from −(2⁵³−1) through 2⁵³−1. Callbacks, class instances, buffers and BigInt require other interfaces. Foreign effects follow B's normal effect rules. Imported code runs with the process's operating-system permissions.

The installed-package tests use two independently published packages and an uncurated named export. The three-runtime example uses Python to decode an artifact path, .NET to check its release channel and JavaScript to check the version range. [Examples and measured coverage](../experiments/node-interop/README.md).

**Node-only Hive preview:** `b build app.bee --target hive --node-only` seals a strictly checked npm-only subset with Node and no Python at runtime. It accepts named calls with scalar results and text-list arguments, plus simple bindings, coalescing, prints and assertions. With edition `0.39-preview` it also loads packages that expose only an ESM import entry. In that edition, `read_input()` consumes UTF-8 text from standard input with universal newlines and rejects invalid UTF-8. It awaits native Promise results (up to 10 seconds for a pending call) and checks their declared types. This does not interrupt synchronous code that blocks Node. Earlier editions support synchronous exports only. Preview can also pass dense `List[Text]`, `List[Int]`, `List[Bool]`, and lists of optional texts, integers, and booleans into another npm call. Preview also supports copied text-key maps with Int, Bool or Text values, with text-key lookup. Integer elements must be exact JavaScript safe integers. An explicit `null` or `undefined` becomes `none` only for optional elements; holes and accessors are rejected. Preview API locks with scalar or list return-value examples are checked against the copied package and bundled Node before sealing. Observed-error examples and project manifests still need the hosted route. It runs trusted packages in the application process, without the hosted worker's output separation or timeout. Use `--storage compact` to trade first-start extraction time for a smaller delivery; the default remains `fast-start`. Leave the flag out for the standard Hive route.

To check a whole Node-only Preview program before publishing, add
`--workflow-cases CASES.json` to the build. Supply an array with 1–8
`{"stdin":"…","stdout":"…"}` examples (up to 64 KiB of UTF-8 each).
The copied application must exit successfully with exact stdout and no
stderr. The cases stay out of the Hive. Run only trusted applications.

### TypeScript package metadata and limits

For installed npm packages, Bee can read one declaration file selected from package metadata, an `index.d.ts`, or a local `@types` package. This static scan can register simple named function signatures without loading the package. It does not run the TypeScript compiler or validate general re-exports, overloads, or generics. There is no `ts:` backend or direct `.ts` source import; packages still run via Node and must expose functions the worker can load.

In the hosted 0.39 preview and its normal Hive builds, a return declared as `Option` maps both JavaScript `undefined` and `null` to Bee `none`, including nested values. For example, `string | undefined` in a package declaration becomes `Option[Text]`. With `--edition 0.39-preview`, Node-only Hive also accepts that convention for its supported scalar options. Earlier editions and the direct JS target still need a wrapper returning `null`. Non-optional returns reject `undefined`.

## Compiled C libraries

`b bind-c rates.toml -o rates` creates a provider next to your Bee source; import it with `use py:rates as c`.
The manifest goes next to the library:

```toml
library = "librates.so"
[functions.scale]
args = ["i32"]
returns = "i32"
```

This uses the Python host and works with Hive. Supported types are `i32`, `u32`, `i64`, `u64`, `f64`, and `bool`. There is no header or ABI inference: declarations must match a trusted library. No pointers, strings, structs, callbacks, or variadic calls.

## Planned other ecosystems

| Runtime | Proposed entry point | Major unresolved problem |
| --- | --- | --- |
| Broader native types | C ABI or WebAssembly/WIT | Ownership/lifetime and unsafe pointers |
| Java | JVM metadata and isolated adapter | Object handles, overloads and concurrency |
| WebAssembly | Component Model/WIT | Full component ABI/runtime and resource transfer |
| Arbitrary .NET | Versioned metadata, generated permission-scoped adapter | General overloads, properties, object lifetimes and side effects |
| Python ecosystem at scale | Typeshed and installed typing metadata | Complex annotations, overloads, side effects and version drift |

A safe and useful general B FFI requires explicit capabilities, effect semantics, nullable/variant/record types, a versioned type schema and targeted adapters. These are research tasks, not accomplished by v0.3.

## B 0.4: supported Python overload, Option and Dict signatures

The discovery reader now supports a **small explicit subset** of `@overload` sets and nullable, dictionary annotations. It never calls Python's `eval` or `get_type_hints` on untrusted annotation expressions. A call with ambiguous return contracts is rejected rather than guessed. See [`examples/polytypes.bee`](../examples/polytypes.bee).

- `int | None`, `Optional[int]`, `Union[int, None]` map to `Option[Int]`.
- `dict[str, float]` maps to `Dict[Text, Float]` and is recursively checked at typed boundaries.
- `@overload` choices are selected by supported argument types; `Any` with ambiguous alternatives is rejected.
- Preview can use the scalar base type of an explicit Python `NewType` import. This discovers the boundary representation, not the provider’s nominal constraints.
- `b inspect py:b_examples.poly_lib --json` shows all supported variants, and all are **assumed interfaces** rather than proven behavior.
- Unsupported annotations such as `TypedDict`, complex unions, `TypeVar` and keyword-only signatures remain unknown. B does not silently pretend they are supported.

## BIR and library coverage in v0.5

`b_lang.interop.ForeignCatalog` records the backend, full symbol name, assumed signature and provenance for supported calls across the five ecosystems. `b ir` exposes the referenced bindings. The Python backend dispatches them to the corresponding runtime adapter. See the [supported import forms](../README.md#execution-and-libraries).

`b audit py:MODULE` reports a narrowly defined *direct public function declaration* coverage metric, **not** a package-level completeness claim. The 2026-11-21 observation found almost no support for large scientific libraries' complex public annotations. See [the full audit](library-audit.md). The compiler still allows dynamic Python calls in non-strict mode, but that is not equivalent to statically checked compatibility.

## Checked source adoption (B 0.7)

Separate from `use`, the `adopt py:MODULE.function as local` operation may statically translate a tiny single-expression Python function into an ordinary native B function. No Python module import is emitted. A source SHA-256 appears in the BIR function origin; unsupported constructs are rejected. The tool does not claim that arbitrary Python code is pure or behaviorally verified. See [source adoption and coverage](source-adoption.md).

## Objects from another language

`foreign type Date = dt.date` names a Python class as an opaque B type. `foreign Date.isocalendar() -> List[Int]` declares a method. B type checks every call to a declared method and guards its result at runtime. It never reads the object's attributes directly. Each method appears in the compiler's assumptions, because its signature is declared, not read. A Python tuple returned at the border becomes a `List`.

### Java libraries (JVM)

Install `b-language[jvm]`. Run `b bind-jvm provider.toml -o local_java`,
then `use py:local_java as j`. Declare local filenames in `jars = [...]`
and, if needed, `licenses = [...]`. Each `[functions.NAME]` specifies
`class`, `method`, `args` and `returns`. It must be a public static method
with an exact signature using `byte`, `short`, `int`, `long`, `float`, `double`, `char`,
`boolean`, `String`, or arrays of these types. Arrays map to Bee lists.
Set `context_loader = true` for a method that discovers services from its
provider JARs. Bee restores the previous thread loader after the call.
`char`, boxed `Character`, and `char[]` use unsigned UTF-16 code units
(0–65535), not Bee Text or full Unicode code points.
Scalar `byte` and `short` are signed and checked before invocation. A
`byte[]` still uses Bee integers 0–255; other integer arrays keep their Java
ranges. Java `float`, boxed `Float`, and `float[]` use IEEE binary32
rounding at the boundary. Use `Float?[]` or `Double?[]` for boxed arrays with
nullable elements; a final `?` also permits a null array. Floats must be finite
and plain `String[]` elements cannot be null. Use
`returns = "String?"` or `returns = "byte[]?"` to map Java `null` to Bee
`none`; empty text and arrays remain present, and unmarked returns reject null.
`String?` and `byte[]?` parameters pass missing Bee values as Java null,
not as empty text or an empty array.
`CharSequence` uses Bee `Text`, passing a Java String and copying returned text.
`CharSequence?[]?` permits both null elements and a null array.
Boxed `Byte`, `Short`, `Integer` and `Long` also map to Bee `Int`.
`BigInteger` and `BigInteger?` use exact Bee integers, with no 64-bit limit.
`BigInteger[]` uses exact `List[Int]` values. `BigInteger[]?` allows a null
array, not null elements.
`OptionalInt` and `OptionalLong` use Bee `Option[Int]` in both directions.
`none` means an empty Java optional, not Java null. Present values must fit
the signed Java width; null returns are rejected. `OptionalDouble` uses
`Option[Float]`, preserves signed zero, and rejects nonfinite values.
`UUID` uses Bee `Text` in 8-4-4-4-12 hexadecimal form; Java returns lowercase text.
Use `UUID?` for null, or `UUID?[]?` for optional elements and an optional array.
`Instant` uses ISO-8601 Bee `Text`; Java returns UTC text without losing
nanosecond precision. Use `Instant?` to preserve null.
`BigDecimal` uses Bee `Text` so Java parses and emits an exact decimal without
binary rounding. Java's canonical text preserves scale and may use exponent
notation. `BigDecimal?` additionally accepts or returns `none`.
`BigDecimal[]` uses `List[Text]`; `BigDecimal[]?` permits a missing list, not null elements.
Append `?` for `Option[Int]`, for example with Guava’s
`Ints.tryParse` and `Longs.tryParse`. Boxed `Boolean` maps to `Bool`; boxed finite `Float` and `Double` map to
Bee `Float`. Add `?` for nullable returns. Boxed returns are
distinct from primitive signatures. The boxed types are also accepted as arguments. Append `?` to pass Bee `none` as Java `null`.
Supply every required JAR explicitly. JAR code must be trusted.
Add `--verify` to check the actual signatures against the copied JARs before
creating a usable provider. This needs a local JVM; it checks signatures
without invoking methods and does not prove library behavior.

For a method that throws, `b qualify` records the fully qualified Java
exception class. A different class blocks verification, even if the message
stays the same. Requalify older locks that recorded only
`java.lang.reflect.InvocationTargetException` against the approved JAR first.

For Linux Hive builds, add `--jvm-runtime PATH` with a self-contained Linux
JRE for your architecture. Hive contains the JARs and Java runtime; the
recipient does not install Java or Python separately.
