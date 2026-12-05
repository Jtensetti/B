"""Numeric proofs must follow preview lexical scope in both frontends."""
from pathlib import Path
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


@pytest.mark.parametrize(("program", "diagnostic"), [
    ("let divisor = 7 - 7\nprint divide_euclidean(9, divisor)\n", "E_DIV_ZERO:"),
    ("print let divisor = 2 - 2 in signed_leftover(9, divisor)\n", "E_DIV_ZERO:"),
    ("print let places = 2 - 3 in show_decimals(1.25, places)\n", "decimals must be >= 0"),
    ("let places = 2 - 3\nprint show_decimals(1.25, places)\n", "decimals must be >= 0"),
])
def test_preview_rejects_proved_numbers_in_their_actual_scope(tmp_path, frontends, program, diagnostic):
    source = tmp_path / "invoice.bee"
    source.write_text(program, encoding="utf-8")
    keep = tmp_path / "keep.hive"
    keep.write_bytes(b"existing deliverable")
    for cmd in frontends:
        issue = invoke(cmd, source, "check", PREVIEW)
        assert issue.returncode == 1 and diagnostic in issue.stderr, issue
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", keep)
        assert built.returncode == 1 and diagnostic in built.stderr, built
        assert keep.read_bytes() == b"existing deliverable"
    older_native = invoke(frontends[1], source, "check", "0.38")
    assert older_native.returncode == 0, older_native


def test_preview_does_not_confuse_shadowed_divisors_or_decimal_places(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text(
        "let divisor = 0\n"
        "let places = -1\n"
        "let cost: Float = let divisor = 4 in 12 / divisor\n"
        "print cost\n"
        "print let divisor = 4 in divide_euclidean(13, divisor)\n"
        "print let places = 2 in show_decimals(3, places)\n",
        encoding="utf-8",
    )
    archives = []
    for i, cmd in enumerate(frontends):
        result = invoke(cmd, source, "run", PREVIEW)
        assert result.returncode == 0 and result.stdout == "3.0\n3\n3.00\n", result
        archive = tmp_path / f"invoice-{i}.hive"
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 0, built
        archives.append(archive)
    older = invoke(frontends[1], source, "check", "0.38")
    assert older.returncode == 1 and "E_DIV_ZERO:" in older.stderr, older
    source.unlink()
    for archive in archives:
        assert subprocess.check_output([*frontends[1], "run", archive], env={"PATH": ""}) == b"3.0\n3\n3.00\n"


@pytest.mark.parametrize("program", [
    "let divisor = 0\nfn fee(divisor: Int) -> Float = 12 / divisor\nprint fee(3)\n",
    "let divisor = 0\nlet totals = summarize divisor in [3, 4] { fee: sum 12 / divisor }\nprint totals.fee\n",
])
def test_preview_rejects_forbidden_shadows_as_name_errors(tmp_path, frontends, program):
    source = tmp_path / "duplicate.bee"
    source.write_text(program, encoding="utf-8")
    for cmd in frontends:
        result = invoke(cmd, source, "check", PREVIEW)
        assert result.returncode == 1 and "E_NAME:" in result.stderr, result


def test_preview_pure_bindings_shadow_globals_without_proof_facts(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    # This specimen deliberately differs in the frozen 0.38 frontend.
    fixture = Path(__file__).with_name("native_fixtures") / "preview_pure_shadow.bee"
    source.write_bytes(fixture.read_bytes())
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode == 1 and "captures global receipts" in frozen.stderr, frozen
    archives = []
    for i, cmd in enumerate(frontends):
        result = invoke(cmd, source, "run", PREVIEW)
        assert (result.returncode, result.stdout, result.stderr) == (0, "4\nkept\n", ""), result
        archive = tmp_path / f"invoice-{i}.hive"
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 0, built
        archives.append(archive)
    source.unlink()
    for archive in archives:
        assert subprocess.check_output([*frontends[1], "run", archive], env={"PATH": ""}) == b"4\nkept\n"


def test_preview_pure_local_does_not_hide_capture_outside_its_scope(tmp_path, frontends):
    source = tmp_path / "escaped-shadow.bee"
    source.write_text(
        "let receipts = [1, 2]\n"
        "fn capture(n: Int) -> List[Int] pure = let first = (let receipts = n in receipts) in receipts\n",
        encoding="utf-8",
    )
    for cmd in frontends:
        issue = invoke(cmd, source, "check", PREVIEW)
        assert issue.returncode == 1 and "E_EFFECT:" in issue.stderr, issue
