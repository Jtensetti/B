"""A native one-pass log report preserves sealed and original semantics."""
import json
import subprocess

from test_rounding_preview import frontends, invoke


def test_text_count_summary_handles_prior_reads_and_long_rows_from_hive(tmp_path, frontends):
    source = tmp_path / "logs.bee"
    source.write_text(
        """let header = next_line()
let s = summarize entry in cut_text(read_input(), "\\n") {
  error: count where begins_with(entry, "ERROR ")
  warn: count where begins_with(entry, "WARN ")
  ingest: count where finishes_with(entry, " service=ingest")
  segments: count
}
print header
print write_typed_json(s)
""",
        encoding="utf-8",
    )
    cases = {
        "HEADER\n": {"error": 0, "warn": 0, "ingest": 0, "segments": 1},
        "HEADER\nERROR xx service=ingest\n\nWARN p\n": {"error": 1, "warn": 1, "ingest": 1, "segments": 4},
        "HEADER\nERROR " + "å" * 15000 + " service=ingest\r\n" + "WARN x service=ingest":
            {"error": 1, "warn": 1, "ingest": 1, "segments": 2},
    }

    def assert_runs(cmd, file, *flags):
        for data, want in cases.items():
            r = subprocess.run([*cmd, "run", file, *flags], input=data, capture_output=True,
                               text=True, timeout=30)
            assert not r.returncode and not r.stderr, r
            title, values = r.stdout.splitlines()
            assert title == "HEADER" and json.loads(values) == want

    archives = []
    for i, cmd in enumerate(frontends):
        assert_runs(cmd, source, "--edition", "0.38")
        output = tmp_path / f"logs-{i}.hive"
        built = invoke(cmd, source, "build", "0.38", "--target", "hive", "-o", output)
        assert not built.returncode, built
        archives.append(output)
    source.unlink()
    for path in archives:
        assert_runs(frontends[1], path)
