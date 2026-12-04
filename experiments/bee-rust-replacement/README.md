# Invoice rollup: Bee replacing a Rust program

The Bee executable contains Bee's engine and program, with no Rust library or host. The separately built Rust executable is a comparison only. Both take JSON on stdin and must return the same report or reject bad input without a report.

```sh
bvm build experiments/bee-rust-replacement/rollup.bee --edition 0.38 --target native -o bee-rollup
bvm build experiments/bee-rust-replacement/rollup-summary.bee --edition 0.38 --target native -o bee-summary
cargo build --manifest-path experiments/bee-rust-replacement/baseline/Cargo.toml --release --locked --offline
python experiments/bee-rust-replacement/compare.py ./bee-rollup experiments/bee-rust-replacement/baseline/target/release/invoice-rollup-reference --bee-summary ./bee-summary
```

Fetch the pinned Cargo dependencies beforehand. On Linux the driver copies only the binaries to a fresh recipient directory and clears PATH. It checks outputs against an independent oracle before timing and uses the same inputs for all arms. The measurements include startup, parsing and output, not compilation. Run under a network-denied environment to test offline execution.
