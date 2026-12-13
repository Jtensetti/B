# Queen's Hive layout, series 1

Register before timing or modifying the engine. Improve the standalone Bee
runtime for the unmodified browser, using general interpreter changes only.
No application names, schemas, input hashes, result caching or workload
detection in the engine. No change to source edition, output, or contracts.

* Compare B 26aab2a7eae6e48ab71b17f88c6d69058df1fa21 against the candidate,
  building the same Queen's Hive 96b9c32af1e0c5e665a083ce814eba40c9c1d4be
  engine/page.bee and engine/commands.bee as edition 0.38, Go 1.27.4,
  darwin/arm64, CGO_ENABLED=0, -mod=vendor -trimpath -buildvcs=false.
  Include the browser's own d1deca2fa9d23661400fc7b8a7c1c0e52924102f
  engine as an additional comparator.
* Freeze a driver before any timings. Use the existing tests/bench_layout.py
  feed (150 stories), a 1,000-story version of the same feed, the browser
  test's deep article (25 nested divs, 1,000 paragraphs with links), and
  100 four-column grids of eight linked cards each with CSS and varying
  widths. Use the browser's Document builder, no network. Measure fresh
  process launch through complete JSON output to a file, excluding HTML
  parsing, fetching and painting. Use /usr/bin/time -l, one warmup, then
  15 measured runs per arm and case, rotating order. Preserve raw timings,
  peak resident set sizes, input and output hashes and every failed result.
* Require at least 2x geometric mean speedup in median elapsed time across
  all four workloads versus current B, at least 30% less median elapsed
  time on **each** and at least 25% less median peak RSS on **each** of
  the three larger cases. On the small feed allow at most 5% median RSS
  growth. Require lower median time and no more than 5% higher median RSS
  versus the browser's pinned engine on every case.
* Require byte-identical output on every measured run. Also require the
  browser's own page and command tests, >=100 varied valid documents with
  independent assertions, >=10 malformed inputs rejected without output,
  differential checks against current B, Go tests and race checks plus
  the historical replay and normal CI on the proposed engine. Keep the
  browser checkout isolated from work in progress. Provide a tested pin
  upgrade for the browser if the gates pass.
* Development profiles and functional tests are separate from acceptance.
  Measure each candidate revision at most once. If a target is missed,
  publish that result and improve the code, keeping the protocol fixed.
  A faster layout process is not a measurement of full browser latency.
