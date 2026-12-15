# Hive: sealed Bee programs

A `.hive` carries a checked program and the local dependencies captured by the selected builders at seal time. The archive preserves captured file contents byte for byte; it does not freeze the host's whole disk, process state, kernel or anything a live service returns. Give the recipient the archive and a matching standalone Bee engine. Make a separate Hive when changing a provider so the previous delivery remains available. Older `.bpack` files use the same format and still work.

## Build and run

If only a pure Bee standalone executable survives, `bvm recover app -o restored.hive`
recovers a portable Hive with the exact embedded Comb, without running the app.
Add `--expect-sha256 HEX` to check a trusted receipt for the executable first.
The restored Hive has its own file checksum. For a standalone Linux Bee executable
with embedded native libraries, add `--native-snapshot` to preserve the entire
executable byte for byte instead. This Hive needs the original OS and architecture;
recovery verifies the embedded files without running them.
For archived storage, add `--compress` after `--native-snapshot`. This changes
the outer archive and its hash, not the executable it restores. The default
keeps the uncompressed representation to avoid decoding that outer layer.
Use `--executable-snapshot` instead for a pure Bee executable on 64-bit Linux,
Windows or macOS. Export Windows programs to a filename ending in `.exe`.
Use `bvm export-native restored.hive -o app` to get that exact executable back
without launching or rebuilding it. An optional `--expect-sha256 HEX` checks
a saved receipt for the snapshot before extraction.
Add `--new` after the receipt for either command to refuse an existing output,
even if another recovery creates it first.
From a multi-target executable snapshot, add `--target OS/ARCH --expect-sha256 HEX`
to recover just that executable into a new output file without slicing first.
Use `bvm verify --embedded-native --expect-sha256 HEX restored.hive` to check
the saved executable and its platform without publishing or starting it.
For a multi-target executable Hive, the same receipt-pinned check verifies
every archived executable before reporting success. Add `--target OS/ARCH`
immediately after `--embedded-native` to check only that executable against
the full archive receipt, without extracting it. Only that target's ABI is
checked against the recipient's allowed requirements.

For a pure B project, the standalone engine builds and runs the portable package, including on machines without Python, Node or Go:

```sh
bvm build app.bee --target hive -o app.hive
bvm run app.hive
```

With a trusted receipt for a portable pure Bee Hive, replace a linked library
without the original source: `bvm replace-hive-library --expect-sha256 HEX OLD.hive --library rates=NEW.comb -o NEW.hive`.
Repeat `--library` to validate and publish several replacements together.
To require the exact approved Comb files, add `--expect-library-sha256 ALIAS=HEX`
for each replacement. Bee checks their bytes before loading the libraries.
Put `--print-sha256` first to print the new Hive receipt only after publication.
A single-Comb ZIP Hive keeps its declared external requirements; hosted Hives are not supported here.
Every replaced operation the program calls must have sealed consumer examples.
Add `--verify-stdio HEX=CASES.json` to run both releases before publishing.
The SHA-256-pinned file contains 1–8 objects with exact UTF-8 `stdin` and
`stdout` strings. An optional `stderr` string pins a Bee error, for example
`{"stdin":"-1\n","stdout":"","stderr":"E_CONTRACT: Precondition of valid failed\n"}`.
This requires exit 1 and one exact diagnostic with code `E_CONTRACT`, `E_ASSERT`,
`E_DIV_ZERO`, `E_TYPE` or `E_VALUE`. Otherwise the case requires exit 0 and
empty stderr. Both paths check all stdout, including output before an error.
All replacements must have approved library receipts. A mismatch leaves
the old Hive unchanged and writes no new Hive.
Bee checks signatures and runs those examples before writing a separate Hive.
This tests the supplied cases, not every possible behavior.

To publish a prebuilt replacement without its source or build tools, use
three trusted SHA-256 values for the old delivery, candidate and exact cases
file. Use the same case format as `--verify-stdio`.

```sh
bvm check-hive-stdio "$OLD_SHA=old.hive" "$NEW_SHA=candidate.hive" \
  "$CASES_SHA=cases.json" --publish release.hive > receipt.json
```

This verifies both payloads and replays the cases with an empty tool PATH and
a fresh cache. Both deliveries must declare one matching target, edition,
entry command and set of external requirements. Use two archives, or two
self-contained Linux native Hives with an executable output name. The output
must be new and its filesystem must support hard links. The unsigned receipt
records the engine, baseline, published bytes and cases file by hash. Keep the
baseline and original engine. Run only trusted programs. Cases cover the
supplied inputs, and the programs still have the user's network permissions.

Keep the receipt exactly as emitted and distribute its SHA-256 separately
through a trusted channel. With the original engine, select the released
archive by default or the original archive with `--baseline`.

```sh
bvm verify --publication "$RECEIPT_SHA=receipt.json" release.hive
bvm run --publication "$RECEIPT_SHA=receipt.json" release.hive
bvm run --publication "$RECEIPT_SHA=receipt.json" --baseline old.hive
```

Both commands check the engine and selected artifact against the receipt.
`verify` also supports self-contained native deliveries. Keep a trusted copy
of the engine itself since this check runs inside it.

For a B client with foreign imports, install the builder in the Python environment containing the intended library versions and install the toolchains needed by the selected providers. Install the intended npm packages alongside the client before sealing. Build on a system compatible with the deployment target:

```sh
python -m pip install '.[bpack]'
b build app.bee --target hive -o app.hive
bvm inspect app.hive
bvm verify app.hive
bvm run app.hive
```

`inspect` prints the edition, target, external requirements and file inventory. `verify` reads and checks the archived payloads without running the client. A checksum detects changes to bytes relative to the manifest. Distribute the hash of the complete package through a trusted channel when recipients need to establish who supplied it.
For an ordinary Preview Hive on Linux or macOS, `--workflow-cases cases.json` checks up
to eight exact stdin/stdout examples against the sealed delivery before publishing.
Use trusted code and cases; this check is not a network sandbox.
Add `--print-workflow-receipt` to write an unsigned JSON record to stdout only
after publication. It records the Hive hash, a canonical hash of the checks,
and how many passed, without including their inputs or outputs. Keep it with
trusted release records; it is not a signature or proof of origin.

For a replacement, supply the original trusted receipt and the same approved
cases. Bee replays both sealed Hives before creating a new output. It refuses
an existing destination. An optional `stderr` in a case requires exit 1 plus
one exact Bee diagnostic, with the same five codes as `--verify-stdio`.
Node-only builds still require successful cases.

```sh
b build app.bee --edition 0.39-preview --target hive --workflow-cases cases.json \
  --print-workflow-receipt -o old.hive > old.json
# After updating the dependency, keep the old delivery and receipt.
b build app.bee --edition 0.39-preview --target hive --workflow-cases cases.json \
  --workflow-baseline old.hive old.json --print-workflow-receipt -o new.hive > new.json
```

Use `bvm inspect --expect-sha256 HEX app.hive` to print the manifest only from
the archive matching a saved receipt, without starting it. Add `--standalone`
before the receipt for a standalone Bee executable.

For a Linux Bee executable, with or without embedded native libraries, use
`bvm inspect-glibc --host-glibc 2.31 --expect-sha256 HEX app`.
Exit 3 means the supplied version is below a numeric loader version requirement
in the engine or a bundled library. On Linux amd64, add `--host-x86-level v1`
(or `v2`–`v4`) before `--expect-sha256` to also compare the supplied host level
with the engine’s Go build baseline. This does not measure native providers’
CPU requirements or prove host compatibility. When present, `elf_interpreter`
names the loader requested by the archived executable, not the current host.
For a portable snapshot, add `--embedded-native --target linux/amd64` before
the host and receipt flags. Only the chosen executable is inspected. Allow
temporary space for the archive and that executable.

With `bvm verify --expect-sha256 HEX app.hive`, the receipt and payload checks
use the same private temporary copy. Allow temporary space for one archive.

Use `bvm pack --expect-sha256 HEX INPUT.hive OUTPUT` to make a standalone
executable from an exact, portable pure Bee archive. The output must be new;
archives with external requirements or additional payloads are refused.
For a smaller program-only executable, take `bvm-pure` and `bvm-pure.sha256`
from the matching CI artifact (use `bvm-pure.exe` on Windows), or build it from `b_lang/nativevm`
with `CGO_ENABLED=0 go build -tags bee_pure_runner -ldflags '-s -w' -o bvm-pure .`
and add `--runner-sha256 RUNNER_HEX bvm-pure` to the pinned pack command.
The same flag works with `bvm build app.bee --target native -o NEW`.
Keep full `bvm` for inspecting or recovering deliveries. The app itself stays
one executable and does not include Bee's compiler or package commands.

Use `bvm export-hive-files --target OS/ARCH --expect-sha256 HEX INPUT -o NEW.zip FILE...`
to recover up to 32 portably named files from one Hive without starting it or
touching its installed cache. For files inside a native executable, put
`--standalone` before `--target`, or use `--embedded-native` for one inside a
recovered executable Hive. Add `--with-receipt` before `--target` to include
the source receipt, target and file checksums in `BEE-RECOVERY.sha256`.
After extraction, run `sha256sum -c BEE-RECOVERY.sha256` in that directory.
Keep the original trusted Hive receipt; the ZIP receipt is not a signature.
Use `--tree DIR` before `--target` instead of listing files to recover a whole
portable subtree (up to 2,048 members and 512 MiB of recovered content).

Use `bvm diff-hive old.hive new.hive` to verify both deliveries and see which
payload files, targets or declared requirements changed without running them.
It compares content rather than compression and does not prove behavioral equivalence.
Add `--require-same` in CI: exit 0 for no changes, 3 for changes (with the same
JSON report), and 1 if the inputs cannot be compared.
Use `--require-same-file PATH` (repeatable) with both receipts to protect a
specific archived file across every target. Other file changes still appear
in the report; a missing or changed protected file gives exit 3. This checks
file contents and mode, not whether the program uses the file.
Use `--require-same-tree DIR` to protect every member under one directory
with the same two receipts, including additions, removals, bytes and modes.
The directory must have members in both deliveries on every target.

For two recovered native Hives, add `--embedded-native` to verify and compare the files sealed inside each executable as well. This does not start either app. Add `--library-names` with both expected Hive SHA-256 receipts to list changed Linux library names where the verified library declares one; the report still identifies each version by its content hash.
With multiple archived executables, use both saved receipts to compare all
targets at once. The result groups the verified embedded changes by target.
With both receipts, `--require-same-embedded` checks the verified embedded files
and requirements, allowing the enclosing executable to change. The same JSON
report is printed; exit 3 means the embedded inputs changed. This does not
prove that a replacement engine behaves identically.
Library names remain available for single-target comparisons only.
To check a separately saved delivery receipt before comparing, pass `--expect-before-sha256 HEX` or `--expect-after-sha256 HEX` (or both).

With both receipts, add `--target OS/ARCH` to an embedded comparison to
check only that exact target in both deliveries. The JSON names the
`selected_target`; this does not verify the other embedded executables.

Use `bvm verify --no-declared-externals app.hive` in CI to reject any Hive that
lists external requirements. Hosted Hives always declare a compatible system ABI;
in CI, use `bvm verify --allow-requirement "A compatible linux/amd64 system ABI" app.hive`
for a Linux x86-64 delivery to allow that one requirement and reject others.
`--allow-requirement` may be repeated. The check verifies the payload and declarations,
not actual independence from external systems. On a new deployment, also run with
networking disabled, a fresh cache, and no original toolchains or project directory.
For native builds, `bvm build app.bee --target hive --requires "smart card"` records
the requirement without changing the execution rules.

For local Python namespaces, Hive collects data from the first regular package on the import path or the directory containing the module. For example, importing `libs.calendar.workdays` from a namespace `libs` keeps calendar data without copying sibling projects. Use `--include-python` to name additional resource packages explicitly. Naming a whole namespace includes its data recursively.

Use `--include-python acme.plugins.csv` for a plugin selected dynamically. Use `--include-npm package-name` for an installed package loaded by name. Both flags are repeatable. Use `--requires "reachable rates service"` to record an external requirement. A package that accesses a live service, device or database still needs that resource to perform the operation. Testing on a fresh machine with representative inputs helps identify dependencies selected only at runtime.

The hosted builder freezes the Python lowering with its edition's runtime. Python packages can carry extension libraries, data, and distribution metadata. npm snapshots include the Node executable, the bridge, the installed dependency tree needed by the selected packages and available project lockfiles. The snapshotter requires a standalone Node distribution with module resolution hooks. Linked npm package trees and native npm addons require additional packaging support. The edition compiler captures Go and Rust workers for local providers and registered standard-library methods. For .NET it publishes the C# provider with dependencies and bundles the selected .NET runtime and the edition's host. It copies the version of hostfxr loaded by the original process. If its path cannot be established inside the SDK, it retains the complete loader directory. Each worker uses the package-relative copy on the recipient's machine. Pure BIR libraries with checked consumer examples can be sealed alongside these hosts. The builder diagnoses other foreign hosts for which it has no snapshotter.

In 0.39 preview, sealing rejects a captured npm dependency if its installed version differs from the version recorded for its path in a v2/v3 lockfile. Reinstall from the lock before sealing. This checks version labels, not the integrity of the installed package against the registry tarball.

On Windows, the Python launcher can include the build's wall-clock timestamp. For a repeatable rebuild, keep the same source, target, toolchain and dependencies, and set a fixed Unix timestamp for the build in PowerShell:

```powershell
$env:SOURCE_DATE_EPOCH = '1767225600'
b build app.bee --target hive -o app.hive
Get-FileHash app.hive -Algorithm SHA256
```

Record the timestamp and compare the entire Hive's SHA-256 with the saved receipt. For Python dependencies with hash-dependent build output, also pin `PYTHONHASHSEED` in the build environment as described by [PyInstaller](https://pyinstaller.org/en/stable/advanced-topics.html#creating-a-reproducible-build). Neither value is required on the recipient machine. A matching hash proves byte identity, not portability across toolchains.

## Platform and storage

Pure BIR runs on a B engine that implements its execution rules. A hosted package records its operating system and CPU architecture and requires a compatible system ABI, including system libraries and a loader. Ship a separate hosted build for each target. The runner selects a matching native target. An explicitly supplied OS emulator can run a suitable engine and package. Architecture selection does not emulate missing hardware.

The default storage profile deduplicates file contents and compresses the archive. For a hosted delivery, the first run creates a verified private cache. On filesystems with hard links, separate programs can share identical library files on disk. Set `BPACK_CACHE` to an absolute, user-controlled directory to choose its location. Its filesystem must permit execution. Removing this cache is safe after the applications have stopped. The next run recreates it offline from the package.

The default `fast-start` storage profile stores recognized native libraries and executables of 128 KiB or more uncompressed. It trades a larger download for less work during initial extraction. `--storage compact` deflates every file for the smallest archive and a slower first start. Measure either with the application and filesystem used in deployment.

With Python 3.14 or newer, `--storage zstd` writes ZIP method 93. Each file
is encoded as a single Zstandard frame. The recipient needs a B engine
with method 93 support.
The decoder is included in the executable and works offline.

`--storage zstd-small-window` uses one standard Zstandard frame per file with a maximum decoding window of 512 KiB. CPython 3.14+ can seal this profile. Existing standalone engines with method-93 support can read it. This profile spends more time compressing at build time. On a 122 MiB Node executable the single-platform package shrank from 42,664,135 to 39,987,758 bytes and sealing took 12.39 seconds versus 0.85 seconds. See the [complete engineering measurements](../experiments/bpack/storage/zstd-window-size.md).

The optional static decoder build embeds upstream Zstandard in `bvm`. It can accelerate first-time extraction of Zstandard members of at least 128 KiB. The engine verifies the ZIP checksum, uncompressed length and content SHA-256 before publishing a file. If acceleration cannot read a member, the engine discards the partial staged output and uses its portable decoder. Recipients use the ordinary `bvm run app.bpack` command.

To build this variant from a local Zstandard 1.5.7 source tree, run the following command at the B repository root. The build machine needs Go, a C compiler and Python. On Windows, add `--zig /path/to/zig.exe` to select the MinGW target. The build and tests use local sources. The resulting executable carries its decoder. Include the Zstandard source distribution's `LICENSE` alongside a redistributed binary. [Build workflow and native artifacts](https://github.com/Jtensetti/B/actions/workflows/bpack-static-zstd.yml) · [Prototype measurements](../experiments/bpack/storage/native-decoder.md)

```sh
python scripts/build_static_zstd.py --test /path/to/zstd-1.5.7 ./bvm
```

Add `--libdeflate /path/to/libdeflate-1.27` to embed the native decoder for indexed DEFLATE blocks as well. This option works with existing indexed ZIP archives. Bound checks, ZIP CRC and the sealed SHA-256 apply before the file is published. The Linux x86-64 [preparation measurements](../experiments/bpack/storage/indexed-native.md) include all timings and peak memory differences.

After `bvm` has fully validated a cached target it writes a launch record to the private cache. It holds the archive's file identity and the identity of every cached file and directory: on Unix the device, inode and change time; on Windows the file ID, change time, size and attributes from a listing of each directory, which must contain nothing else. Full validation on Windows rehashes every cached file, because the attributes of an ordinary file lookup there omit the change time. A later start that finds all of them unchanged executes the entry without reading the archive again. Any difference, including an added or removed cached file, falls back to full validation.

To move first-start extraction into installation, run `bvm prepare app.bpack` once as the user who will run the program. Add `--expect-sha256 HEX` before the filename to require the saved delivery receipt, and `--allow-requirement REQUIREMENT` or `--no-declared-externals` to check the archive's declared requirements before preparing it. Preparation verifies the files and records the native entry and its package-relative arguments without executing it. The first subsequent start checks that the archive and cached tree still match that record. Linux and macOS use file identity and change times. Windows checks directory membership and the live identity and change time of each file. A changed record takes the full verification path. The cache and its validation records must remain under the user's control. [Six-platform .NET loader sizes and measured first launches after installation](../experiments/bpack/storage/hosted-start.md)

## Format and compatibility

The portable compact representation begins with the two ASCII bytes `B2`, the little-endian CRC-32 (IEEE) of the following compressed payload, and one raw DEFLATE stream containing the BIR. The BIR carries its edition. The runner checks the checksum and BIR before execution and rejects extra bytes. The compact profile adds 6 bytes to the compressed payload, so a payload of 120 bytes or more stays within a 5% format overhead. The checksum detects damage; it is not a signature, and neither was the SHA-256 of the earlier form. Runners still accept that earlier form, `BPB1`: the magic, a 32-byte SHA-256 digest of the payload, and the stream. The current compact decoder accepts up to 128 MiB of inflated BIR. Larger pure programs use the general archive. The [frozen compact example](../tests/native_fixtures/bpack/compact-v1.bpack) prints `42`.

The general archive uses ZIP with `bpack.json` and `blobs/<sha256>`. Version 1 declares its edition, external requirements, and targets with a relative executable entry or the built-in `@bir` entry. Each target file has a logical path, byte length, digest and executable flag. The same bytes can appear at several paths with one stored blob. For large compressed blobs, the optional manifest field `deflate_restarts` maps a blob digest to compressed byte offsets for independent 1 MiB blocks. The runner can decompress several blocks concurrently and verifies the entire file before use. A standard ZIP reader can also decode the full stream. The standalone reader supports both forms, including the [original ZIP form for pure BIR](../tests/native_fixtures/bpack/zip-v1.bpack).

The [registered measurements and results](../experiments/bpack/README.md) compare each program to the same executable or BIR run outside its archive. They include empty-cache and warm-cache starts, elapsed time after startup, memory, format overhead and shared disk space. Emulation and native results are reported separately.

### Combine target-specific builds

Given native builds of the same application and edition, run
`bvm combine -o app.bpack linux-amd64.bpack windows-arm64.bpack …`
with the actual input filenames. Give each recipient this one archive and the engine
for their OS and architecture. The combiner retains each selected target's entry,
compressed bytes and file digests, and stores shared blobs once. It rejects duplicate
OS/architecture pairs. The owner chooses matching application builds. A compact pure
BIR package already runs unchanged on every supported engine.

With saved receipts, put `--expect-sha256 HEX` before each input. Bee only
combines those exact archives, and the output must be a new path.

To distribute only one exact target from a trusted combined archive, use
`bvm slice-hive --target linux/amd64 --expect-sha256 HEX app.hive -o linux.hive`.
The new file preserves that target’s compressed payloads without rebuilding or
overwriting the input. It keeps external requirements, except that a verified
set of exact executable snapshots with only their respective system ABI
requirements keeps just the selected ABI so it can be exported again.

Recover an individual file, such as a Java JAR, from a receipt-pinned ZIP Hive
without starting the program:
`bvm export-hive-file --target linux/amd64 --expect-sha256 HEX app.hive jvm/providers/my_lib/library.jar -o library.jar`.
Use the exact member path listed by `bvm inspect`. Bee verifies the archive
receipt and the selected file. It writes a new data file, not an executable,
and does not unpack the rest of the delivery.

For a standalone executable with a directly embedded native Hive, add
`--standalone` before `--target` and use the SHA-256 of the entire executable.
For example, this can recover a pinned library without the original Hive,
compiler, or source files.

For a receipt-pinned Hive containing recovered executables, use
`--embedded-native` before `--target` to take one file from the specified
executable's embedded native Hive. The receipt is for the outer archive.
Only the chosen executable is staged, and it is never run or published.
