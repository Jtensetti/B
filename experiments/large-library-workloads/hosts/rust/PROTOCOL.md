# Rust standard library, UTF-8 literal replacement

On 64-bit Linux, exercise Rust str::replace from the hosted B compiler using
rs:std.str and from a direct Rust executable. For each of 262,144 records, the
input text is "id=🦀/Å;note=🦀/Å;" where the first ring is U+00C5 and the
second is U+0041 followed by U+030A. Replace the exact sequence U+1F980,
U+002F, U+00C5 with "OK". The entire output must be "id=OK;note=🦀/Å;"
repeated 262,144 times, preserving the decomposed spelling and the final LF.
Both programs read one UTF-8 line, invoke the public replacement operation and
print its result. Generate fixtures and their independent expected bytes outside
the timed process.

Use the fixed B source checkout at the protocol commit and the same Rust
toolchain for its bridge and the direct caller. Compile the direct program in
release mode and exercise both programs once on one record before measurement.
Then run three fresh processes per caller in order B/direct, direct/B, B/direct.
Use the parent suite's measurement function to time startup, processing and
output and sample aggregate Linux process-tree RSS at approximately 10 ms.
Every invocation must exit successfully, match all expected bytes, finish in
12 s and stay within 512 MiB sampled RSS. Record every invocation and digest.
A missing tool, setup failure or invalid memory reading cannot earn a pass.
This tests large UTF-8 data across one standard-library API in one environment.
