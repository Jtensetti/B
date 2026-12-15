# Small text dictionaries, series 3

Register on Linux amd64 after the cross-language comparison and before
editing the typed reader. On the existing 5,000-bin fixture, 100 iterations
of BenchmarkRuntimeProgram at 628d879f allocated 11,238,593 bytes and
95,514 objects per iteration. A sampled alloc_space profile charged 44.72%
to object.set and 11.81% to newObject. Test whether the VM's existing
four inline cells can avoid hash maps in small typed dictionaries. Preserve
key order, fallback, diagnostics, mutation, copies and promotion on growth.

Compare the VM at 628d879f against one candidate. Use Go 1.25.14 with
CGO_ENABLED=0, vendored code, trimpath and buildvcs=false for executables.
Use edition 0.38, the warehouse input and program next to this comparison,
and a separate application control from Queen's Hive 7a34574. Generate
the latter using 150 consecutive copies of test_responsive_media.CARD,
Document('https://example.test/').finish(width=1024), and json.dumps defaults.
Require these input digests in order.

* 61205f6e1f112cd9c44afd38905b6ef0db0340e4ab2406371c50a425c3c058e6
* 918e9713e06b47890597c4dc569d9fc44d46dfc884e133f1c71c92a4a6764414

Use the same fresh-process trial and peak RSS wrapper as series 2, one
warmup pair then 32 pairs with alternating order per input. Start with
628d879f. Require identical bytes and successful exits including warmups,
128 valid and 16 rejected document checks, full Go tests and race checks.
Require at least 25% fewer allocated bytes and objects on the warehouse
input (100 iterations using the same BIR with BenchmarkRuntimeProgram),
at least 10% lower median latency and peak RSS, and no p95 loss.
On the application control allow no more than 5% regression for each of
the three process metrics. Save failures, no reruns or pooling. This
is a separate experimental candidate. Do not advance the browser pin
based on these two workloads alone.
