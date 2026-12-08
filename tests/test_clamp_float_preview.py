"""keep_between returns the selected value as its inferred Preview type."""
import shutil
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


SOURCE = """\
fn band(v: Int, lo: Int, hi: Float) -> Float = keep_between(v, lo, hi)
print spell(keep_between(5, 0.0, 9.0))
print spell(band(-1, 0, 9.0))
print spell(band(20, 0, 9.0))
print spell(keep_between(-0.0, 0, 9))
print spell(keep_between(5, 0, 9))
"""
EXPECTED = "5.0\n0.0\n9.0\n-0.0\n5\n"


def test_preview_clamp_result_widens_before_spelling(tmp_path, frontends):
    source = tmp_path / "reading.bee"
    source.write_text(SOURCE, encoding="utf-8")
    for command in frontends:
        run = invoke(command, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, EXPECTED, ""), run
        old = invoke(command, source, "run", "0.38")
        assert (old.returncode, old.stdout.splitlines()[0], old.stderr) == (0, "5", ""), old
    node = shutil.which("node")
    if node:
        js = tmp_path / "reading.cjs"
        built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", js)
        assert not built.returncode, built
        run = subprocess.run([node, js], capture_output=True, text=True, timeout=30)
        assert (run.returncode, run.stdout, run.stderr) == (0, EXPECTED, ""), run
    hive = tmp_path / "reading.hive"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "hive", "-o", hive)
    assert not built.returncode, built
    source.unlink()
    run = subprocess.run([*frontends[1], "run", hive], capture_output=True, text=True, timeout=30)
    assert (run.returncode, run.stdout, run.stderr) == (0, EXPECTED, ""), run
