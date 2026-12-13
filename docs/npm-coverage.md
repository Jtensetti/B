# npm declaration discovery in Bee 0.39 Preview

A Bee program can use these installed npm packages without handwritten
`foreign` declarations. Save this as `main.bee` in an empty project.

```bee
use js:"path-exists" as files
use js:"strip-ansi" as ansi
use js:"escape-html" as html
print files.pathExists(".")
print html.default(ansi.default("Bee & <蜂>"))
```

Install the tested versions and run the checked program. The commands
use the installed Bee CLI. From a development environment with the project
on `PYTHONPATH`, substitute `python -m b_lang.cli` for `b`. The hosted Hive
build also requires PyInstaller.

```sh
npm install --ignore-scripts --save-exact path-exists@5.0.0 strip-ansi@7.1.0 escape-html@1.0.3 @types/escape-html@1.0.4
b check main.bee --strict --edition 0.39-preview
b run main.bee --strict --edition 0.39-preview
```

The check reads package metadata and declaration files without initializing
the packages. The run executes trusted code and prints

```text
True
Bee &amp; &lt;蜂&gt;
```

The three calls exercise different interfaces.

| Entry | Declared interface used by Bee | Runtime behavior exercised |
| --- | --- | --- |
| `path-exists` | `pathExists(path: string): Promise<boolean>` | Await a native Promise and check the returned Bool |
| `strip-ansi` | ESM `export default function stripAnsi(string: string): string` | Call the default export, including an ANSI escape sequence in the examples below |
| `escape-html` | Separate `@types/escape-html` with `export = escapeHTML` | Invoke a callable CommonJS module through `.default` |

## Check behavior and move the Hive

Save these examples as `cases.json`. The output for `pathExists` depends on
the actual filesystem. Run this from a project without `no-such-path.txt`.

```json
{
  "js:path-exists.pathExists": [["."], ["./no-such-path.txt"]],
  "js:strip-ansi.default": [["\u001b[33mBee\u001b[0m"]],
  "js:escape-html.default": [["<Bee>"], []]
}
```

```sh
b qualify main.bee --edition 0.39-preview --cases cases.json
b verify-api main.bee --edition 0.39-preview --require-examples
b build main.bee --strict --edition 0.39-preview --target hive -o hosted.hive
b build main.bee --strict --edition 0.39-preview --target hive --node-only -o app.hive
b build main.bee --strict --edition 0.39-preview --target hive --node-only --storage compact -o small.hive
```

The Node-only build checks the program again against the staged packages,
including the selected external declaration package. It also checks the
recorded examples with the copied runtime before publishing. To replay,
copy the Hive to a separate directory or compatible machine with `bvm`
and run `bvm run app.hive`. Node is included.

On macOS arm64 with standalone Node 24.24.0, all three operations were
recorded and verified. The installed transitive dependency was
`ansi-regex@6.6.0`. The hosted Hive and both Node-only builds reproduced
the two output lines from a fresh cache with an empty `PATH` and the
original `node_modules` directory moved away. The hosted Hive used 144,238,553 bytes. Node-only
fast-start storage used 122,887,744 bytes and compact storage used 39,635,824
bytes, including Node. These are measurements of this delivery on one platform.

A separate check with `nanoid@3.3.11` used the conditional entry for
`use js:"nanoid/async" as ids`. Both a hosted run and a Node-only Hive
printed a 21-character string from `print ids.nanoid()`. The strings
differed. A sealed package graph does not freeze random input, external
services, the clock or the filesystem.

## What the scanner accepts

* The Preview reader selects a declaration near the source. It recognizes
  exact and single-star package export keys, checks the require condition
  first, then the import condition for an import-only entry. It recognizes
  `.d.ts`, `.d.mts` and `.d.cts`. A subpath needs its own entry or an
  explicit mapping. Bee never guesses a subpath API from root declarations.
* Top-level function declarations, function-valued constants, local export
  aliases and default functions can supply a signature. A direct callable
  CommonJS export is available as `.default` when it lacks an own
  `default` property.
* A supported `Promise<T>` result uses Bee's type for `T`. For example,
  `Promise<string | undefined>` yields `Option[Text]`. A rejected Promise
  or a value outside the expected shape fails the call. A native Promise
  is awaited even when a declaration describes only the eventual value.
  Bee does not turn a parameter or a nested list of promises into plain
  values.
* Byte-array results (`Buffer`, `Uint8Array`) map to `List[Int]`.
  `Float32Array` and `Float64Array` results map to `List[Float]`.

The scanner reads one file and does not implement the TypeScript compiler.
It cannot resolve arbitrary aliases across files, generics, overloads,
callbacks, classes or arbitrary package export conditions. It skips
ambiguous repeated callable signatures. A successful declaration check
assumes a contract and the runtime checks returned values. Examples cover
only the calls supplied. The [Node-only subset](interop.md) still limits
which checked programs can ship through that route. These additions are
specific to the 0.39 Preview reader. Frozen source editions keep their
original behavior.
