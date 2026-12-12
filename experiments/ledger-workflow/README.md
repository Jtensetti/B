# Public ledger workflow

Run `python experiments/ledger-workflow/compare.py --out /tmp/ledger.json` on Linux with `bvm`, `rustc`, Node and Bun on PATH. The [existing ledger example](../../tests/test_hive_library_replacement.py) takes 125, −8 and 600. Every lane must build, reject the same drift at 600, accept the same refactor and restore both accepted versions into new directories after deletion of the build tree. SHA-256 covers each delivery file. Each restore uses an empty tool PATH and three fresh launches. It still shares the OS and network.

Bee ships its runner and Hive and replaces a Comb without client source. Rust recompiles a stripped executable. Node and Bun ship their runtime and CommonJS files. Each arm includes file copies, hashes and output checks. Bee checks replacements inside one command. Peers use this driver's equivalent old and new process checks. External command counts exclude internal children and file operations. Each arm needs one automated invocation. These counts cannot establish lower human effort.

Single observations include filesystem caching. Compare individual phases and total bytes, keeping the [registered cost limits](../bpack-series8/results/README.md), [maintenance sessions](../maintenance-haiku/series-1/PROTOCOL.md) and [blind gate](../blind-library-upgrades/README.md) separate.
