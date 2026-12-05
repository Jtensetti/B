"""Both preview compilers use the condition known when a Boolean RHS runs."""
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_option_narrows_on_shortcircuit_rhs(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text(
        "let cents: Option[Int] = read_json(read_input())\n"
        "print cents != none and cents > 1\n"
        "print cents == none or cents > 1\n"
        "print not (cents == none) and cents > 1\n"
        "print (cents != none and cents > 0) and cents > 1\n",
        encoding="utf-8",
    )
    cases = {
        "null\n": "False\nTrue\nFalse\nFalse\n",
        "1\n": "False\nFalse\nFalse\nFalse\n",
        "4\n": "True\nTrue\nTrue\nTrue\n",
    }
    # The frozen hosted compiler must keep its old acceptance behavior.
    frozen = invoke(frontends[0], source, "check", "0.38")
    assert frozen.returncode and "E_TYPE" in frozen.stderr, frozen
    archives = []
    for i, cmd in enumerate(frontends):
        checked = invoke(cmd, source, "check", PREVIEW)
        assert checked.returncode == 0, checked
        for data, expected in cases.items():
            direct = subprocess.run([*cmd, "run", source, "--edition", PREVIEW], input=data,
                                    capture_output=True, text=True, timeout=30)
            assert (direct.returncode, direct.stdout, direct.stderr) == (0, expected, ""), direct
        archive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for archive in archives:
        for data, expected in cases.items():
            replay = subprocess.run([*frontends[1], "run", archive], input=data,
                                    capture_output=True, text=True, timeout=30)
            assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


@pytest.mark.parametrize("expr", [
    "cents == none and cents > 1",
    "cents != none or cents > 1",
    "(cents != none or true) and cents > 1",
])
def test_preview_does_not_narrow_the_unproved_path(tmp_path, frontends, expr):
    source = tmp_path / "invalid.bee"
    source.write_text("let cents: Option[Int] = read_json(read_input())\n" + f"print {expr}\n")
    artifact = tmp_path / "kept.hive"
    artifact.write_bytes(b"approved output")
    for cmd in frontends:
        rejected = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", artifact)
        assert rejected.returncode and "E_TYPE" in rejected.stderr, rejected
        assert artifact.read_bytes() == b"approved output"
