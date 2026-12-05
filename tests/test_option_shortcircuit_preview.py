"""Both preview compilers use the condition known when a Boolean RHS runs."""
import os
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


@pytest.mark.parametrize("conditional", [
    "if item != none and not (none == item) then int_only(item) else -1",
    "if item == none or none == item then -1 else int_only(item)",
    "if not (item == none or none == item) then int_only(item) else -1",
])
def test_preview_does_not_unwrap_nested_option_twice_for_one_fact(tmp_path, frontends, conditional):
    source = tmp_path / "nested.bee"
    source.write_text(
        "fn int_only(amount: Int) -> Int = amount + 1\n"
        "let item: Option[Option[Int]] = read_json(read_input())\n"
        f"print {conditional}\n",
        encoding="utf-8",
    )
    old = invoke(frontends[1], source, "check", "0.38")
    assert old.returncode == 0, old
    output = tmp_path / "keep.hive"
    output.write_bytes(b"approved package")
    for cmd in frontends:
        checked = invoke(cmd, source, "check")
        assert checked.returncode and "E_TYPE" in checked.stderr, checked
        rejected = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", output)
        assert rejected.returncode and "E_TYPE" in rejected.stderr, rejected
        assert output.read_bytes() == b"approved package"


def test_preview_keeps_one_refinement_for_nested_options_and_each_distinct_name(tmp_path, frontends):
    source = tmp_path / "guarded.bee"
    source.write_text(
        "fn present(amount: Option[Int]) -> Int = amount ?? -9\n"
        "let total: Option[Option[Int]] = read_json(read_input())\n"
        "let left: Option[Int] = 3\n"
        "let right: Option[Int] = 4\n"
        "print if total != none and not (none == total) then present(total) else -1\n"
        "print if left != none and right != none then left + right else 0\n",
        encoding="utf-8",
    )
    archives = []
    for i, cmd in enumerate(frontends):
        out = tmp_path / f"guarded-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", out)
        assert sealed.returncode == 0, sealed
        archives.append(out)
    source.unlink()
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        for data, expected in (("4", "4\n7\n"), ("null", "-1\n7\n")):
            answer = subprocess.run([*frontends[1], "run", archive], input=data, capture_output=True,
                                    text=True, timeout=30, cwd=tmp_path, env=env)
            assert (answer.returncode, answer.stdout, answer.stderr) == (0, expected, ""), answer
