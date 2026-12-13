# A Bee compiler that can rebuild itself

Starting point is main at 1b60d2e1b4c282681c35bc56cbca5f9f5dfbf202.
The subject is a new, explicitly bounded subset of Bee 0.39-preview.
The goal is to remove the original source compiler from the rebuild loop.
The Bee virtual machine remains necessary. This is an engineering gate,
not an independent blind study or a comparison with other languages.

## Gates fixed before the first self-build

1. A single plain Bee source file implements tokenization, parsing,
   name resolution, type checks, diagnostics and Comb generation.
   No imports, foreign helpers, compiler intrinsics, template copy of
   the compiler or special casing its source. Use the existing engine unmodified.
2. Seed from that file with the existing standalone compiler. From then on,
   run the new compiler on its own source from stdin. Its Comb must be
   executable by the existing engine. The first, second and third
   self-generated Combs must be byte-identical. The seed can differ.
3. Compile from a sealed Hive with a clean working directory and no
   toolchain on PATH. Require the same output. Also prove that a changed
   diagnostic in the source produces a working compiler with the changed
   behavior. Measure the seed Hive size with a ceiling of 64 KiB, excluding
   the shared engine. Disclose the engine size separately.
4. Test the sealed compiler and a self-built generation on all 32 cases in
   [cases.json](cases.json), SHA-256
   `fdf6ac0791e293ce2d55e1fb9b0bb190643d4a2f390aa0500baf99dae8582026`.
   All 16 positive cases must execute with the independently specified output
   and agree with the original compiler. All 16 negatives must give the
   specified error class and a source line, with no executable program.
   These are development tests, frozen after checking their expectations
   against the original compiler. Keep them unchanged through any repairs.
5. Check on a local Apple Silicon host and automate verification on the six
   native CI runner types. Record results, including failures, revisions and
   any unverified platforms. Timings are descriptive, with no ranking claim.

The subset includes functions with signatures, self-recursion, local
bindings, records, Int, Bool, Text, lists, filtered comprehensions, optional
index fallback, conditions, assertions and I/O. It need not accept all valid
Bee source. Its output uses ordinary BIR v2, including the edition marker.
The result does not qualify any new condition in the permanence study.
