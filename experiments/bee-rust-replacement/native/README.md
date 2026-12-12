# Linux native comparison, series 1

Locked before timing on the 97d51d2 baseline. This supplementary suite leaves the
[existing invoice experiment](../README.md) and preservation protocols intact.

* Signed ledger rollup, rank selection by ordering, UTF-8 service logs (25,000
  rows each) and 120 calls to the same zlib on 1 MiB. Inputs, oracle and
  mandatory rule edits are in [cases.py](cases.py). Numeric inputs use canonical
  signed decimal JSON arrays within i64. This is not a JSON conformance test.
* Compare ordinary self-contained native Hive, edition 0.39-preview, against
  rustc edition 2021 at optimization level 3. Use a single logical CPU and seven
  paired trials per case, alternating order. Time each clean application build
  and subsequent edited rebuild in the same directory with incremental rustc.
  Both compilers, the shared clock and zlib are preinstalled inputs. Bee rebuilds
  the app in full. Require the exact oracle answer before and after each edit.
* Launch clean builds in fresh directories with empty application caches
  (OS page cache retained). Cold time runs from launch to receipt of the full
  first answer. Include input decoding and output. Record Linux wait4 peak RSS.
  Inside each process use the same monotonic clock around just the computation
  after input decoding and before output. Both CRC arms first check the standard
  test vector. No subtraction, retry or outlier removal.
* Every measured Bee cold start must be below 500 ms. Every Bee kernel time
  must be at most its paired Rust time. Publish every pair, including losses.
  A missing or incorrect answer, missing trial or mismatched process fails.
  No aggregate can rescue a failed case.

From a clean checkout on Debian/Ubuntu Linux amd64 or arm64, choose an
available CPU and a new filename. Requires Go, cc, libseccomp, zlib1g, Python
and a separate rustc for the comparator. The driver builds the vendored
Bee engine with cgo, denies network calls and checks the Hive inventory.
Each recipient has an empty PATH. Build and delivery bytes include embedded
libraries for Bee. Rust links to the same shared objects, with their copy
excluded from compile time and included in delivery size.

```sh
python -m unittest discover -s experiments/bee-rust-replacement/native
python experiments/bee-rust-replacement/native/compare_native.py --cpu 0 --output native.json
```

A timing loss exits 1 with all observations in JSON. Clean and edited
launches are scored separately. A failure in either fails the whole series.

Both kernels call the same C clock through their own foreign-call boundaries.
The locked rank case measures sorting and reading the cutoff in both arms.
Rust also reads the first and last values before the second clock call. Bee
reads those two values while formatting the answer. No correction is applied.
