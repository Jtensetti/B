# Standalone VM cost on frozen programs

The runtime changes reduce temporary values in the interpreter. They preserve the published Comb format. The comparison below holds the compiler source, browser source, Comb files and standard input fixed. It measures the interpreter changes in isolation.

## Results

The baseline is `7aed49819036e6d0d9610c4ad2da1b7b01f24e8f`. The CLI baseline was built from `1b60d2e1b4c282681c35bc56cbca5f9f5dfbf202`, whose `b_lang/nativevm` Git tree is identical to the fixed revision. The candidate uses that tree with only `machine.go`, `local_scope.go`, `parameter_guard.go`, `values.go`, `words.go` and `runtime_cost.go` replaced. Go 1.27.4 ran on Darwin arm64 with six logical CPUs and CGO disabled. These measurements were made on a shared machine.

| Workload | Allocated MB per execution, before → after | Allocations per execution, before → after | CLI median ms, before → after | Median paired time ratio | Faster pairs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Compiler compiling its own 26,525 bytes | 70.56 → 26.15 | 1,457,237 → 551,070 | 197.08 → 145.25 | 0.725 | 10/10 |
| Queen's Hive, 150 news entries | 5.00 → 3.73 | 106,801 → 72,288 | 27.71 → 26.75 | 0.926 | 9/10 |
| Queen's Hive, 1,000 news entries | 31.69 → 24.01 | 624,863 → 429,557 | 130.92 → 110.01 | 0.902 | 10/10 |
| Queen's Hive, nested article | 23.22 → 16.38 | 384,560 → 201,937 | 80.58 → 74.46 | 0.916 | 10/10 |
| Queen's Hive, 100 grids | 28.85 → 20.41 | 740,961 → 519,060 | 127.52 → 113.30 | 0.938 | 8/10 |
| Payment journal, 10,000 synthetic rows | 0.32 → 0.32 | 113 → 113 | 13.33 → 14.14 | 1.073 | 3/10 |

The payment journal already uses a fused JSON reduction. Its allocation count stayed flat and the median CLI time increased. The smaller feed also showed noisy VM-only timings. Timing varied substantially with system load. The results describe these samples only.

- Allocation figures are medians of three Go benchmark runs of five executions each, using a fresh VM and reader per execution, an already loaded program and discarded output. MB means one million bytes allocated over the execution. Peak live memory, model costs and energy consumption were outside this measurement.
- CLI timings include launching a new process, loading Comb, passing input and collecting output through pipes. After one warm-up pair per workload, ten pairs alternated the order of the two executables. Each pair used the same bytes. The paired ratio is the median of candidate time divided by baseline time within each pair. The two time columns are separate medians.
- Every CLI sample exited successfully, produced empty stderr and matched the baseline stdout byte for byte. The compiler also reproduced its own 196,309-byte seed, SHA-256 `df57a39e4733c4e9556a5f347bd7ae8730fc201c495136331c6c55ecf1f219f4`. The browser fixtures exercise the page engine after HTML parsing and before painting. Historical replay across 38 editions found zero differences in 491 executed program/edition combinations. One web-only case remained outside VM execution.

## What changed

- Small frames hold six bindings inline. Consecutive lexical bindings install values in order, and the VM clears released references before caching at most 256 frames. Metered comparisons continue to charge every expression.
- Exact arithmetic on integers with magnitudes of at most 31 bits uses signed 64-bit intermediates. Each VM lazily reuses immutable results from 0 through 255. Larger values, mixed numeric types, division and remainder retain the general arithmetic rules. Reductions own their mutable accumulators.
- Direct split consumers can count, index or visit segments without building the source list. Negative indices and trailing empty segments use the ordinary non-overlapping split rules. Range comprehensions can visit indices directly. Reservations for unfiltered result lists are capped at 4,096 entries.
- List addition allocates one independent result. Text concatenation collects bounded chains in evaluation order. Literal membership checks examine the whole list for purity before skipping construction.
- A named record projection can share an ordered field layout. Values and nested defensive copies remain independent. Nested lists can be borrowed across a function boundary after checking the actual values. Conversions, missing fields, malformed values and unsupported shapes use the normal guard path.

## Reproduce the comparison

Run from the root of the Bee repository. Use a clean temporary directory for the two source trees. The source of the compiler being measured comes from the fixed revision.

```sh
set -eu
base=7aed49819036e6d0d9610c4ad2da1b7b01f24e8f
vm=b_lang/nativevm
work=$(mktemp -d)
mkdir "$work/before"
git archive "$base" "$vm" | tar -xf - -C "$work/before"
cp -R "$work/before" "$work/after"
for file in machine.go local_scope.go parameter_guard.go values.go words.go runtime_cost.go runtime_cost_test.go
do
    cp "$vm/$file" "$work/after/$vm/"
done
export CGO_ENABLED=0
for version in before after
do
    cp "$vm/runtime_cost_bench_test.go" "$work/$version/$vm/"
    (
        cd "$work/$version/$vm"
        go test ./...
        go test -c -o "$work/$version.test" .
        go build -trimpath -buildvcs=false -ldflags '-s -w' -o "$work/$version.bvm" .
    )
done
git show "$base:bootstrap/compiler.bee" > "$work/compiler.bee"
git show "$base:examples/payment-reconciliation/journal.bee" > "$work/journal.bee"
cd "$work"
for file in compiler journal
do
    ./before.bvm build "$file.bee" --edition 0.39-preview --target comb -o "$file.comb"
done
for version in before after
do
    ./"$version.bvm" run compiler.comb < compiler.bee > "$version.out"
    cmp compiler.comb "$version.out"
done
export BEE_BENCH_COMB="$work/compiler.comb" BEE_BENCH_INPUT="$work/compiler.bee"
for version in before after after before before after
do
    ./"$version.test" -test.run '^$' -test.bench '^BenchmarkRuntimeProgram$' -test.benchtime 5x -test.benchmem
done
```

For the page engine, export the absolute path of a Queen's Hive repository as `BROWSER`. Continue in the temporary directory. The fixture generator uses its document parser locally without fetching pages.

```sh
mkdir browser
git -C "$BROWSER" archive 96b9c32af1e0c5e665a083ce814eba40c9c1d4be engine host b.toml | tar -xf - -C browser
./before.bvm build browser/engine/page.bee --edition 0.38 --target comb -o page.comb
PYTHONPATH="$work/browser/host" python3 - <<'PY'
from document import Document
from pathlib import Path
import json

def fixture(name, html):
    doc = Document("https://example.test/")
    doc.feed(html)
    Path(name + ".json").write_bytes(json.dumps(doc.finish()).encode())

for name, rows, styles in [("feed", 150, 24), ("feed1000", 1000, 19)]:
    css = "".join(f".feed > .item{i} {{color: #{i:06x}}}" for i in range(styles))
    body = "".join(f'<p class="item{i%24}"><b>Artikel {i}</b> och en länk <a href="/{i}">Läs</a></p>' for i in range(rows))
    fixture(name, f'<style>{css}</style><main class="feed">{body}</main>')
fixture("article", "<div>" * 25 + "<p><a>word</a></p>" * 1000 + "</div>" * 25)
html = "<style>.grid{display:grid;gap:8px}.grid > .card{color:#ab302c}.card a{font-weight:bold}</style>"
for row in range(100):
    html += f'<section class="grid" style="grid-template-columns:{100+row}px 1fr {2+row%3}fr 90px">'
    html += "".join(f'<article class="card"><a href="/{row}/{i}">Kort {row}-{i}</a></article>' for i in range(8))
    html += "</section>"
fixture("grids", html)
journal = [
    {"kind": "sale" if i%2 else "refund", "amount_ore": i,
     "control_ore": i if i%2 else -i, "manual": i%13 == 0}
    for i in range(1, 10001)
]
Path("journal.json").write_bytes(json.dumps(journal).encode())
PY
```

Use the same benchmark loop with `BEE_BENCH_COMB` set to `page.comb` and `BEE_BENCH_INPUT` set to each generated layout file, then `journal.comb` with `journal.json`. To time fresh CLI processes, run this script in the temporary directory.

```python
import random, statistics, subprocess, time
from pathlib import Path

cases = ["compiler", "feed", "feed1000", "article", "grids", "journal"]
samples = {name: [] for name in cases}
expected = {}
rng = random.Random(12)
for turn in range(-1, 10):
    rng.shuffle(cases)
    for name in cases:
        program = name if name in {"compiler", "journal"} else "page"
        data = Path(name + (".bee" if name == "compiler" else ".json")).read_bytes()
        times = {}
        order = ["before", "after"]
        if turn % 2:
            order.reverse()
        for version in order:
            start = time.perf_counter_ns()
            p = subprocess.run([f"./{version}.bvm", "run", program + ".comb"],
                               input=data, capture_output=True, check=True)
            times[version] = (time.perf_counter_ns() - start) / 1e6
            assert not p.stderr and p.stdout == expected.setdefault(name, p.stdout)
        if turn >= 0:
            samples[name].append((times["before"], times["after"]))
for name, rows in samples.items():
    ratios = [b / a for a, b in rows]
    print(name, *map(statistics.median, zip(*rows)), statistics.median(ratios),
          sum(ratio < 1 for ratio in ratios), "of", len(rows))
```

## Smaller standalone deployments

The pure runner previously initialized a regular expression used only to
read Bee source. Deferring that initialization until the first decimal
token lets Go remove the matcher from parser-free programs. The source
reader still uses the identical expression, shared through `sync.Once`.

The following macOS arm64 builds compare the two revisions around this
change with CGO disabled, Go 1.27.4, `-trimpath`, and `-ldflags '-s -w'`.
Each application uses the same Comb on both sides. The engine is included.

| Standalone executable | Original bytes | New bytes |
| --- | ---: | ---: |
| Invoice summary | 3,798,185 | 3,611,417 |
| Preview compiler as a stdin to stdout application | 4,518,364 | 4,331,596 |
| BIR index reader | 3,896,533 | 3,709,765 |
| Full seed engine | 5,683,986 | 5,683,986 |

The invoice binary shrank by 186,768 bytes (4.92%). It still exceeds the
[Go comparator](../experiments/toolchain/COMPETITION.md) by 1,099,799 bytes.
All 11 invoice cases per input size passed before and after the change,
and 491 executions in the historical corpus had no differences. In a
three-pair exploratory run under shared load, median one-million-row
latency rose from 111.299 ms to 125.868 ms. This result warrants a repeat
on an idle machine. No throughput improvement is established.
