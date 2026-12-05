"""Fused tally preserves comprehension behavior and works on sealed Hive."""
import subprocess

from b_lang import native


def test_tally_comprehension_preserves_stream_and_effect_order(tmp_path):
    bvm = native.engine()

    def run(source, stdin, expected):
        path = tmp_path / "report.bee"
        hive = tmp_path / "report.hive"
        path.write_text(source, encoding="utf-8")
        subprocess.run([bvm, "build", path, "--edition", "0.38", "--target", "hive", "-o", hive],
                       check=True, capture_output=True, timeout=30)
        path.unlink()
        result = subprocess.run([bvm, "run", hive], cwd=tmp_path, input=stdin,
                                capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    run('print tally([row for row in cut_text(read_input(), "\\r\\n") where begins_with(row, "paid,")])\n',
        "paid," + "Å" * 17000 + "\r\nunpaid\npaid,nested\r\npaid,tail\r\n", "2\n")
    run('print tally([row for row in cut_text(read_input(), "\\r\\n") where "timeout 日本" in row])\n',
        "code=timeout 日本 field" + "Å" * 17000 + "\r\nnot present\nembedded timeout 日本\r\n", "2\n")
    run('print tally([row for row in cut_text(read_input(), "\\n") where "" in row])\n',
        "one\n", "2\n")
    run('print tally([row for row in cut_text(read_input(), "\\n")])\n', "x\n", "2\n")
    run('print tally([next_line() for x in [1, 2, 3] where x != 2])\nprint next_line()\n',
        "one\ntwo\nthree\n", "2\nthree\n")
    run('print tally({"same": x for x in [1, 2, 3]})\n', "", "1\n")

    bad = tmp_path / "bad.bee"
    bad.write_text('print tally([x for x in cut_text(read_input(), "")])\n', encoding="utf-8")
    result = subprocess.run([bvm, "run", bad, "--edition", "0.38"], input="paid", text=True,
                            capture_output=True, timeout=30)
    assert result.returncode == 1 and not result.stdout and "empty separator" in result.stderr
