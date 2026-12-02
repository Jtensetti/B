# Cold launch: reuse the identity of verified files

On Linux and macOS, the launcher now shares the file identities collected
during fresh-cache publication instead of asking the OS for each of those
files again when it writes a warm-start record. It still checks directory
identities; a changed file causes warm launch to fall back to full verification.
Windows still verifies the full tree. All package formats and cost ceilings
are unchanged.

An exploratory Linux x86-64 control ran 20 alternating pairs against a
1,025-file package with a fresh cache per launch, GOMAXPROCS=1 and a tiny
native entry point. Median wall-clock time decreased from 23.82 to 22.70 ms.
15 pairs got faster and five got slower. See the [complete timings](cold-metadata.json)
and [control driver](cold_metadata.py). This measures the cost of the metadata
path; it is not a qualifying permanence experiment and does not change the
series 8 result.
