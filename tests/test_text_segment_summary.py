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
  embedded: count where "x service" in entry
  segments: count
}
print header
print write_typed_json(s)
""",
        encoding="utf-8",
    )
    cases = {
        "HEADER\n": {"error": 0, "warn": 0, "ingest": 0, "embedded": 0, "segments": 1},
        "HEADER\nERROR xx service=ingest\n\nWARN p\n": {"error": 1, "warn": 1, "ingest": 1, "embedded": 1, "segments": 4},
        "HEADER\nERROR " + "å" * 15000 + " service=ingest\r\n" + "WARN x service=ingest":
            {"error": 1, "warn": 1, "ingest": 1, "embedded": 1, "segments": 2},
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


def test_windows_log_separator_preserves_bare_lf_and_split_utf8(tmp_path, frontends):
    source = tmp_path / "windows_logs.bee"
    source.write_text(
        """let s = summarize entry in cut_text(read_input(), "\\r\\n") {
  error: count where begins_with(entry, "ERROR ")
  ingest: count where finishes_with(entry, " service=ingest")
  segments: count
}
print write_typed_json(s)
""",
        encoding="utf-8",
    )
    archives = []
    for i, frontend in enumerate(frontends):
        out = tmp_path / f"windows-{i}.hive"
        result = invoke(frontend, source, "build", "0.38", "--target", "hive", "-o", out)
        assert not result.returncode, result
        archives.append(out)
    source.unlink()
    cases = {
        b"": {"error": 0, "ingest": 0, "segments": 1},
        b"ERROR x service=ingest\r\n\r\nERROR y\nINFO service=ingest\r\n":
            {"error": 2, "ingest": 2, "segments": 4},
        ("ERROR " + "å" * 32764 + " service=ingest\r\nINFO bare\n").encode():
            {"error": 1, "ingest": 1, "segments": 2},
    }
    for archive in archives:
        for content, expected in cases.items():
            reply = subprocess.run([*frontends[1], "run", archive], input=content,
                                   capture_output=True, timeout=30)
            assert not reply.returncode and not reply.stderr, reply
            assert json.loads(reply.stdout) == expected


def test_compound_log_filters_replay_from_both_hives(tmp_path, frontends):
    from test_rounding_preview import PREVIEW

    source = tmp_path / "ops.bee"
    source.write_text(
        """let s = summarize entry in cut_text(read_input(), "\\n") {
  pages: count where (begins_with(entry, "ERROR ") and " service=payments " in entry) or finishes_with(entry, " timeout")
  investigates: count where begins_with(entry, "WARN ") and not ("service=test" in entry)
  segments: count
}
print write_typed_json(s)
""", encoding="utf-8")
    data = ("ERROR " + "å" * 32770 + " service=payments failed\n"
            "ERROR service=test timeout\nWARN Å service=test\nWARN Malmö service=ingest\n")
    expected = {"pages": 2, "investigates": 1, "segments": 5}

    def assert_output(command, env=None):
        answer = subprocess.run(command, input=data, capture_output=True, text=True, timeout=30, env=env)
        assert not answer.returncode and not answer.stderr, answer
        assert json.loads(answer.stdout) == expected

    archives = []
    for i, frontend in enumerate(frontends):
        assert_output([*frontend, "run", source, "--edition", PREVIEW])
        destination = tmp_path / f"ops-{i}.hive"
        built = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", destination)
        assert not built.returncode, built
        archives.append(destination)
    source.unlink()
    for archive in archives:
        assert_output([*frontends[1], "run", archive])
