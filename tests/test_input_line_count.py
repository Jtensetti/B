"""Count a line's runes without consuming the next line, including in Hive."""
import subprocess

from test_rounding_preview import frontends, invoke


def test_native_hive_counts_text_and_preserves_next_line(tmp_path, frontends):
    source = tmp_path / "survey.bee"
    source.write_text("print tally(next_line())\nprint next_line()\n", encoding="utf-8")
    archives = []
    for i, frontend in enumerate(frontends):
        out = tmp_path / f"report-{i}.hive"
        result = invoke(frontend, source, "build", "0.38", "--target", "hive", "-o", out)
        assert not result.returncode, result
        archives.append(out)
    source.unlink()
    examples = {
        b"": b"0\n\n",
        b"\r\r\nnext\r\n": b"0\nnext\n",
        ("x" * 4095 + "Åe\u0301🙂" + "\r" * 10000 + "\nnext\n").encode(): b"4099\nnext\n",
        ("Åe\u0301🙂" * 9000).encode(): b"36000\n\n",
    }
    for archive in archives:
        for content, expected in examples.items():
            reply = subprocess.run([*frontends[1], "run", archive], input=content, capture_output=True, timeout=30)
            assert (reply.returncode, reply.stdout, reply.stderr) == (0, expected, b""), reply
