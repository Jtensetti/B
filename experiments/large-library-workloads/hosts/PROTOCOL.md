# Large inputs across the npm, .NET and Go bridges

Freeze this protocol before collecting observations. On 64-bit Linux, run each
ordinary hosted B program against a direct caller of the same installed library
on identical UTF-8 input. Each direct caller and B program reads one line and
prints one result. A trailing LF delimits the line and is outside the data.

| Library and call | Input and independent expected output | Wall time | Aggregate RSS |
|---|---|---:|---:|
| npm semver 7.8.5, maxSatisfying | 131,072 comma-separated distinct versions. For positions i starting at zero, j = (8191 × i) mod 131072. The version is (j div 65536).((j div 256) mod 256).(j mod 256). The greatest version satisfying ">=0.0.0 <1.128.0" is 1.127.255. | 12 s | 512 MiB |
| .NET System.Text.RegularExpressions.Regex.Replace | Repeat "A=0123;B=987;C=z;" 262,144 times. Replace every match of "=[0-9]+;" with "=#;". Entire output must equal "A=#;B=#;C=z;" repeated 262,144 times. | 12 s | 512 MiB |
| Go unicode/utf8.RuneCountInString | Repeat four Unicode scalar values U+00C5, U+0065, U+0301, U+1F642 exactly 524,288 times. Count 2,097,152 scalar values. | 12 s | 512 MiB |

Use the repository's npm lockfile. Build direct .NET and Go callers and warm
the bridges with one tiny invocation before timing. Use the same libraries and
versions in both programs. Exclude fixture generation and compilation of the
host tools. Include fresh process startup, B checking, parsing, bridge
serialization, library work and printing. Use three pairs per workload in
order B/direct, direct/B, B/direct. Keep every measured result. Compare exact
stdout bytes, including the final LF, and record a SHA-256 digest.

Measure monotonic wall time and maximum sampled sum of resident memory of the
direct process and its descendants. On Linux read resident pages from procfs
at approximately 10 ms intervals. Shared resident pages can be counted in
multiple processes and short-lived peaks can go unobserved. Apply the fixed
budgets to every invocation. Record wrong output, abnormal exit, timeout and
budget failures. An unavailable tool or failed warmup must not produce a pass.
The evaluation covers one third-party npm package and two standard-library
operations. It does not measure ecosystem-wide API coverage or model tokens.
