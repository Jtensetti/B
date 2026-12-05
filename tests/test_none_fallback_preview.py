"""Both preview compilers use the fallback when the left type is None."""
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_none_fallback_has_the_right_type_and_replays(tmp_path, frontends):
    source = tmp_path / "defaults.bee"
    source.write_text(
        "let rows: List[Int] = none ?? []\n"
        "let missing: Option[List[Int]] = none\n"
        "print write_typed_json(rows)\n"
        "print write_typed_json(none ?? {})\n"
        "print write_typed_json(none ?? missing ?? [9])\n"
        "print none ?? 42\n"
        "print false ?? true\n"
        "print write_typed_json([1] ?? [])\n"
        'print write_typed_json({"a": 1} ?? {})\n',
        encoding="utf-8",
    )
    expected = '[]\n{}\n[9]\n42\nFalse\n[1]\n{"a": 1}\n'
    archives = []
    for index, compiler in enumerate(frontends):
        result = invoke(compiler, source, "run")
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        archive = tmp_path / f"defaults-{index}.hive"
        result = invoke(compiler, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert result.returncode == 0, result
        archives.append(archive)
    source.write_text("print write_typed_json(none ?? [])\n", encoding="utf-8")
    frozen = invoke(frontends[0], source, "run", "0.38")
    assert (frozen.returncode, frozen.stdout, frozen.stderr) == (0, "null\n", ""), frozen
    source.unlink()
    for archive in archives:
        result = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_preview_none_fallback_preserves_evaluation_order(tmp_path, frontends):
    source = tmp_path / "effects.bee"
    source.write_text(
        'fn check_input() -> None = let n: Int = read_json(read_input()) in none\n'
        'print check_input() ?? 42\n'
        'let existing: Option[Int] = 9\n'
        'print existing ?? (1 / (if read_input() == "ok" then 1 else 0))\n',
        encoding="utf-8",
    )
    for compiler in frontends:
        args = [*compiler, "run", source, "--edition", PREVIEW]
        good = subprocess.run(args, input="7\n", capture_output=True, text=True, timeout=30)
        assert (good.returncode, good.stdout, good.stderr) == (0, "42\n9.0\n", ""), good
        bad = subprocess.run(args, input='"bad"\n', capture_output=True, text=True, timeout=30)
        assert bad.returncode and not bad.stdout and "expected int" in bad.stderr.lower(), bad


@pytest.mark.parametrize("expr", ['1 ?? []', '"ok" ?? {}', '[1] ?? {}', '{"a": 1} ?? []'])
def test_preview_rejects_an_empty_fallback_with_the_wrong_shape(tmp_path, frontends, expr):
    source = tmp_path / "defaults.bee"
    source.write_text(f"print {expr}\n", encoding="utf-8")
    artifact = tmp_path / "approved.hive"
    artifact.write_bytes(b"already approved")
    for compiler in frontends:
        rejected = invoke(compiler, source, "build", PREVIEW, "--target", "hive", "-o", artifact)
        assert rejected.returncode and "E_TYPE" in rejected.stderr, rejected
        assert artifact.read_bytes() == b"already approved"
    frozen = invoke(frontends[0], source, "run", "0.38")
    assert frozen.returncode == 0, frozen
