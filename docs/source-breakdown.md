# What runs a Bee program?

The standalone [`bee` compiler](../bootstrap/compiler.bee) reads and checks
Preview source in Bee. It can compile itself. Its [Go driver](../b_lang/nativevm/dispatch_toolchain.go)
loads modules, runs the virtual machine and handles Hive archives. A pure
Preview program can run with just the packaged executable.

The [hosted `b` command](../b_lang/cli.py) uses Python for additional language
features, web builds and library integration. The [Go](../go), [Rust](../rust)
and [.NET](../dotnet) hosts support calls into those ecosystems. Each host
is relevant when a program uses the corresponding library.

## Where the bytes come from

[At 9f73c37](https://github.com/Jtensetti/B/tree/9f73c3768dcedeb904ae7ecdf55e5df70655d2cb),
two studies kept **540 source files** across 432 program snapshots.
Those snapshots hold 93.2% of the TypeScript bytes and 68.8% of the Bee bytes.
All TypeScript files belong to experiments. Tests and experiments together
account for 71.7% of the Python bytes.

![Bee makes up 11.2% of measured source bytes and 6.6% in the toolchain directories.](source-breakdown.svg)

Each row counts files and gives their sizes in bytes. The last column sums
the six byte columns. Each tracked path counts once, including identical copies.

| Language | Files | Toolchain | Tests | Studies | Snapshots | Upstream | Other | Total bytes |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Assembly | 1 | 1767 | 0 | 0 | 0 | 0 | 0 | 1767 |
| Bee | 438 | 135154 | 1970 | 136290 | 745464 | 0 | 65277 | 1084155 |
| C | 9 | 638 | 0 | 12561 | 0 | 0 | 0 | 13199 |
| C# | 114 | 17999 | 0 | 101443 | 408613 | 0 | 0 | 528055 |
| CSS | 59 | 0 | 0 | 8600 | 461250 | 0 | 0 | 469850 |
| Go | 369 | 723741 | 294070 | 112237 | 220331 | 173275 | 0 | 1523654 |
| HTML | 59 | 0 | 0 | 5457 | 12870 | 0 | 0 | 18327 |
| JavaScript | 22 | 11406 | 0 | 23774 | 0 | 0 | 0 | 35180 |
| Lark | 1 | 10547 | 0 | 0 | 0 | 0 | 0 | 10547 |
| PowerShell | 3 | 0 | 0 | 1731 | 0 | 0 | 0 | 1731 |
| Python | 775 | 1132834 | 1363340 | 1445828 | 267982 | 0 | 81971 | 4291955 |
| Rust | 124 | 20970 | 0 | 121929 | 339163 | 0 | 0 | 482062 |
| Shell | 14 | 0 | 0 | 8663 | 0 | 0 | 41481 | 50144 |
| Swift | 1 | 0 | 0 | 1381 | 0 | 0 | 0 | 1381 |
| TypeScript | 137 | 0 | 0 | 77370 | 1066140 | 0 | 0 | 1143510 |
| Total | 2126 | 2055056 | 1659380 | 2057264 | 3521813 | 173275 | 188729 | 9655517 |

The [counter](../scripts/source-breakdown.bee) groups regular files by
extension and path. It reads sizes from Git so local builds and line-ending
conversions cannot change the result. It counts `.bee` for Bee and skips
legacy aliases, extensionless scripts, archives, data, documentation and
other extensions outside its list.

- **Snapshots** covers the saved submissions in the [six-language study](../experiments/sibling-study/snapshots) and the [web study](../experiments/web-lifecycle-study/runs/snapshots). **Studies** covers the rest of `experiments/`.
- **Upstream** covers the [TOML dependency](../b_lang/nativevm/vendor) and the [Zstandard reader](../b_lang/nativevm/internal/zstd/UPSTREAM.md).
- **Tests** covers `tests/` and remaining `*_test.go` files.
- **Toolchain** covers the remaining files under `b_lang/`, `bootstrap/`, `go/`, `dotnet/` and `rust/`. This includes the seed compiler, bootstrap examples and verification code. An individual build uses a subset of these files.
- **Other** covers examples, design projects, packaging and scripts. In the chart, “Other” groups languages outside the four named ones.

## Reproduce the table

From the repository root with the [standalone compiler](../experiments/toolchain/README.md)
on PATH, run the following command. Substitute `HEAD` for the revision to
measure a new commit.

```sh
git ls-tree -r --format='%(objectmode)%x09%(objectsize)%x09%(path)' 9f73c3768dcedeb904ae7ecdf55e5df70655d2cb |
  bee run scripts/source-breakdown.bee
```

## GitHub language detection

GitHub uses [Linguist](https://github.com/github-linguist/linguist/blob/main/docs/how-linguist-works.md)
for its language bar. Bee currently has a [TextMate grammar](../editors/vscode/b-language)
and shares its extension with unrelated languages. The [Linguist discussion](https://github.com/github-linguist/linguist/discussions/8417)
covers how to distinguish them. A future submission needs [evidence of independent use](https://github.com/github-linguist/linguist/blob/main/CONTRIBUTING.md#language-extension-and-filename-usage-requirements).

The [repository attributes](../.gitattributes) exclude the two snapshot folders
from the GitHub bar across all languages and mark the upstream Zstandard
reader as vendored. The table above includes both so their contribution
stays visible.
