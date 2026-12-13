# Streaming reconciliation, series 1

Base f12f92a654047f580cf319bfca9f1f91efa4b668. Register before observations.
Goal: reconcile a million invoices in less median wall time and less memory
than the repository's Rust executable, and check a ten-million-entry journal
on a non-seekable input. This measures a particular replacement. The existing
56-pair kernel, overhead, and independent study gates remain separate.

1. On Linux x86-64, CPU 8, Go 1.24.11 (CGO disabled, vendored, trimpath,
   buildvcs=false) and the locked release Rust reference, run the unmodified
   ../bee-rust-replacement/compare.py. First 25,000, then 1,000,000 rows.
   At both sizes keep all three executables, eleven acceptance cases, seven
   shuffled trials, and all observations. Use 0.38 for both Bee programs.
   The primary arm is the existing rollup-summary.bee at 1,000,000. Require
   strictly lower median completion time and median peak RSS than Rust and,
   in every primary trial, RSS <= 32,768 KiB and time < 500 ms. Report the
   list version and 25,000-row series in full regardless of result.
2. On the same machine, stream a separate 0.39-preview payment journal with
   sales, refunds, booleans and exact integer amounts into both a relocated
   executable and Hive without a tool PATH. Verify an independently computed
   answer for 10,000,000 records. Require refusal with no report after one
   million valid records then a syntax, type or business-rule error, plus a
   10,000,001-row limit failure. Every recipient must have positive peak RSS
   <= 32,768 KiB. No seeking, temporary input replay or partial publication.
3. Exercise additional schemas, shuffled and escaped fields, arbitrary-width
   integers, malformed input, error precedence, later reads and list reuse.
   Require matching retained behavior and zero historical replay differences.
   Pass Go tests and race checks, source and archive checks, reviewed GitHub
   integration and green CI on the exact main tree.

Freeze the journal driver and inputs before first timings. Record commit,
toolchains, input digests, all trials, failed gates and environmental errors.
Measure the base and each measured code revision once, including final main.
No dropping observations, repeating binaries for a better score, changing
the comparisons, or recognizing a particular program or schema. Functional
checks and profiling for development are separate from the timed release run.
