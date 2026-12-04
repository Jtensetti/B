# Bee scalar machine-code trial

On Linux x86-64, build bvm from this branch and run `python experiments/bee-scalar-aot/check.py /path/to/bvm`. The trial assembles Bee's existing subtitle policy, checks all 6,144 frozen cases, and verifies that the generated shared object has no declared dynamic library dependencies. Compile tools are not in the delivered object.

The experimental `bvm lab-scalar-asm input.comb function_name` emits GNU assembly for one function. It currently handles Int/Bool inputs and Int/Bool or literal Text outputs. Its System V ABI is `int bee_scalar(const int64_t *args, size_t count, struct { int64_t number; const char *text; size_t length; } *out)`. Text is a byte string owned by the object. Returns 0 and leaves the result untouched outside the supported exact integer range or on an invalid argument. There is no automatic interpreter fallback or Hive integration yet.

`bench.py /path/to/bvm` compares the generated kernel with a separate Rust 1.87 implementation using the same measurement driver. It excludes input parsing, startup, and publication; it is not an end-to-end app benchmark.

`hive_replay.py /path/to/bvm` builds a separate lab engine with the generated kernel linked in. It replays the unchanged original Hive, uses the VM for out-of-range values and for a different version of the policy, and never loads native code from the archive. Add `--pairs 13` for end-to-end timings. The production engine is unchanged.

The lab can also apply the same compiled policy to unfiltered lists of direct record-field calls in chunks. It falls back for computed arguments, changed functions or unsupported data, including an out-of-range value in a late chunk. The standard engine still does not select native code.
