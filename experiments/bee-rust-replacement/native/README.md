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
