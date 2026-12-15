# A sealed Go, Python and npm program on macOS

The [catalog client](resolve.bee) calls Go's URL decoder, Python's JSON
parser and Node's semver 7.8.5. The ordinary hosted CLI runs it with
edition 0.39-preview. An earlier [static experiment](../toolchain/foreign-workflows.md)
using the live vocabulary rejected `read_input`. With the declared Preview
vocabulary and the actual adapters, the unchanged file passed strict checking
and all six existing output cases. These results belong to the hosted CLI.

The [release test](../../tests/test_release_interop.py) also rejects a type
error at each of the three library boundaries, checks the packaged runtimes,
deletes the temporary project and replays the release with an empty PATH.
One wrong runtime value and a mismatched receipt must both be refused.

## Size and startup

All four deliveries had identical launch metadata and 126 file records,
including paths, lengths, executable flags and SHA-256 values. They contain
121 distinct blobs. The sum of file sizes is 164,655,243 bytes before
deduplication and 148,343,761 after deduplication, before ZIP compression.
The engine is separate. All 24 output checks and 40 timed invocations passed.

| Storage | Archive bytes | Empty cache, ms | Reused cache, ms |
| --- | ---: | ---: | ---: |
| fast-start | 148,376,781 | 857.0 | 470.4 |
| compact | 51,308,964 | 614.4 | 181.4 |
| zstd | 48,372,155 | 1,009.5 | 186.9 |
| zstd-small-window | 46,117,759 | 919.7 | 186.4 |

The smallest archive saves 68.9% compared with the default. Compression
reduces transfer size. The installed file contents are identical. Times
include launching a new engine, checking the archive pin, running the
packaged application and reading the result. Each cell is the median of
five measurements on a shared Apple Silicon computer. Empty cache refers
to a new Hive cache. The operating system's filesystem cache was uncontrolled.
Individual small-window cold starts ranged from 739 to 2,522 ms. A larger
sample and additional platforms are needed to select new defaults.
[Raw measurements](storage-macos.json) include every observation and order.

## Reproduce

Use the trusted project checkout with the hosted CLI, Python 3.14 with
Zstandard and the bpack extra, Go and Node. Run from the repository root.
The script checks the hashes of the cases and checks all launch and file
records across profiles. Separate builds can differ on other systems.
The measurement requires matching payloads. Run only trusted deliveries.

```sh
set -eu
npm ci --prefix experiments/node-interop --ignore-scripts --no-audit --no-fund
work=$(mktemp -d)
driver=experiments/node-interop/storage.py
python3 -I "$driver" --write-cases "$work/cases.json"
for profile in fast-start compact zstd zstd-small-window; do
  python3 -m b_lang.cli build experiments/node-interop/resolve.bee \
    --strict --edition 0.39-preview --target hive --storage "$profile" \
    --workflow-cases "$work/cases.json" --print-workflow-receipt \
    -o "$work/$profile.hive" > "$work/$profile.json"
done
python3 -I "$driver" --engine "$BVM" --archives "$work" --out "$work/results.json"
```

The measured builds used macOS ARM64, Python 3.14.6 and Go 1.27.4. The
fast-start archive was built separately and matched the release test's
approved hash. The two Zstandard builds also replayed the compact archive
as a pinned workflow baseline. This experiment targets relocation. It does
not enforce network isolation or remove operating-system dependencies.
