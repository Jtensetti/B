# Structured timestamp compilation experiment

A lab-only Go overlay compiles three typed Bee timestamp functions from Comb. No installed reader or archive is altered. Only the exact validated test program activates prelinked code; other programs use the interpreter.

Run `python clock_aot_trial.py /path/to/B /path/to/raw_vtt --json results.json` with Go, a C compiler and repository objects including the #72 tree. Run the entire command in a network-denied Linux environment for offline proof. The Rust executable is a separate comparison, not included in either Bee delivery.

Pass `--markup` to also lower basic markup handling and sound-effect detection. This compares that reader, the timestamp-only reader, and the stock reader on identical files.

Pass `--cues` to also lower cue boundaries and records with one verified capture of the input lines. This compares against the markup-only reader and stock reader.

Pass `--report` to also lower the stateful findings pass. The comparison keeps parsing and packaging the same and uses the cue-only reader as the intermediate control.

Add `--normalize` to `--report` to compare one-pass scalar replacement tables with the report-only reader. On seven offline Linux pairs of 25,000 cues, this was faster in only two pairs for either delivery, so it remains off.

The separate invoice reduction uses the same typed expression lowerer. Run `python invoice_aot_trial.py /path/to/B /path/to/rollup-summary.bee /path/to/invoice-rollup-reference --json invoice.json` with the fixed source and baseline from #59. The ordinary Bee JSON decoder and checks still run.
