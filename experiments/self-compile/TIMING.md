# Timing the rebuild

This is an exploratory comparison. Development elapsed times and a CPU
profile informed the changes. There is no independent or blind ranking.
Freeze the driver before the paired run. Compare 37b643c with 14dfdf5 on
the complete source of 14dfdf5 and use the unchanged Go front end as a
third control. Include process creation, reading the input, loading the
compiler and collecting the entire Comb on stdout. The Go CLI reads a
source file, the two Bee compilers read stdin and load a Comb from disk.
All three run with the same bvm binary. Reject any byte difference.
Rotate the order each round. Discard three warmup rounds. Report all
15 additional samples per path and the median per path, including any
slowdown. This measures a developer workflow on one host. It cannot
establish a performance advantage for Bee programs in general.
