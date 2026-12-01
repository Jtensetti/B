# Large library workloads, series 1

This development benchmark asks whether the hosted B CLI can call selected real
scientific libraries directly, on large inputs, within fixed time and memory
budgets. Freeze this protocol before collecting timings. Use B from the tested
checkout, Python 3.11 or later on 64-bit Linux, and the same interpreter,
library installations, input and numerical thread count (one) for both paths.

| Workload | Operations and input | Required output | Maximum wall time per invocation | Maximum peak RSS |
|---|---|---|---:|---:|
| NumPy dot | Integer range from 0 to 4,194,303, remainder modulo 1,024, dot product of the result with itself | 4,096 × sum of the squares from 0 to 1,023 | 5 s | 300 MiB |
| SciPy filter | The same length integer range, SciPy ndimage maximum_filter1d of width 3, default reflected edges, NumPy sum | Sum from 0 to 4,194,303 plus 4,194,303 | 7 s | 450 MiB |
| pandas CSV | Read an on-disk CSV containing 1,048,576 rows with integer columns row_id = i and amount = (i mod 64) − 32, starting at i = 0. Convert using numpy.asarray, count rows and sum each column | 1,048,576 rows, row_id sum n(n−1)/2 and amount sum −n/2 | 8 s | 450 MiB |

Use the ordinary hosted `b run` entry point on a .bee file with dynamic
`py:` imports, matched against Python source that calls the same public APIs.
No custom Python adapter, prebuilt B executable or data reduction outside
the timed process is allowed. Each child starts a fresh interpreter. Include
CLI startup, parsing, imports, computation and printing. Create the CSV before
timing. Filesystem caches may be warm. Collect three consecutive pairs per
workload, with B first, Python first, then B first. Preserve every result.
Measure elapsed time with a monotonic wall clock and process peak resident
memory with Linux wait4 in KiB. Report each measurement and the versions.
Apply both absolute budgets to every invocation, including the direct control.
A nonzero exit, timeout, wrong output or exceeded budget fails the workload.
A missing dependency is an unavailable result rather than a passing run.

The budgets are proposed engineering ceilings for the named operations. The
experiment covers only these API calls on this host. It does not assess static
API coverage, independent fault detection, other ecosystems, native execution,
or zero-copy behavior. Peak memory is not a measurement of bytes copied.
