"""Currency operators resolve to decimal intrinsics independently of user names."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


FEES = """fn charge(x: Money[SEK], y: Money[SEK]) -> Money[SEK] pure = x + y
fn deduct(x: Money[SEK], y: Money[SEK]) -> Money[SEK] pure = x - y
fn exchange(n: Money[USD], r: Rate[SEK, USD]) -> Money[SEK] pure = n * r
print charge(0.1 SEK, 0.2 SEK) as SEK
print deduct(0.3 SEK, 0.2 SEK) as SEK
print exchange(0.1 USD, 3 SEK per USD) as SEK
"""
EXPECTED = "0.3\n0.1\n0.3\n"


def test_preview_currency_operators(tmp_path, frontends):
    source = tmp_path / "fees.bee"
    source.write_text(FEES, encoding="utf-8")
    for cli in frontends:
        result = invoke(cli, source, "run")
        assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED, ""), result


@pytest.mark.parametrize("target", ["py", "js"])
def test_preview_currency_exports(tmp_path, target):
    runtime = sys.executable if target == "py" else shutil.which("node")
    if not runtime:
        pytest.skip("install Node to check the JS target")
    source = tmp_path / "fees.bee"
    source.write_text(FEES, encoding="utf-8")
    output = source.with_suffix(".py" if target == "py" else ".cjs")
    build = invoke([sys.executable, "-m", "b_lang.cli"], source, "build",
                   PREVIEW, "--target", target, "-o", output)
    assert not build.returncode, build
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([runtime, output], cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(root)},
                            capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED, ""), result


def test_preview_user_functions_cannot_capture_currency_operators(tmp_path, frontends):
    source = tmp_path / "shadow.bee"
    source.write_text("fn credit(a: Float, b: Float) -> Float pure = 0.4\n"
                      "fn money_add(a: Float, b: Float) -> Float pure = 0.5\n"
                      + FEES + "print credit(0.1, 0.2)\nprint money_add(0.1, 0.2)\n")
    for cli in frontends:
        result = invoke(cli, source, "run")
        assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED + "0.4\n0.5\n", ""), result


@pytest.mark.parametrize(("program", "codes"), [
    ("print money_add(0.1, 0.2)", ("E_NAME:",)),
    ("fn mix(x: Money[SEK], y: Money[USD]) -> Money[SEK] pure = x + y", ("E_UNIT:", "E_TYPE:")),
    ('print credit(0.3, "bad")', ("E_TYPE:",)),
    ("print debit(0.3)", ("E_ARITY:",)),
    ("print scale_money(3 SEK, 2)", ("E_UNIT:",)),
])
def test_preview_rejects_retired_names_and_bad_currency_calls(tmp_path, frontends, program, codes):
    source = tmp_path / "invalid.bee"
    source.write_text(program, encoding="utf-8")
    for cli in frontends:
        result = invoke(cli, source, "check")
        assert result.returncode == 1 and any(code in result.stderr for code in codes), result


@pytest.mark.parametrize(("edition", "calls"), [
    ("0.37", "print money_add(0.1, 0.2)\nprint money_sub(0.3, 0.2)\nprint money_mul(0.1, 3)"),
    ("0.38", "print credit(0.1, 0.2)\nprint debit(0.3, 0.2)\nprint scale_money(0.1, 3)"),
    (PREVIEW, "print credit(0.1, 0.2)\nprint debit(0.3, 0.2)\nprint scale_money(0.1, 3)"),
])
def test_decimal_calls_follow_each_readers_vocabulary(tmp_path, frontends, edition, calls):
    source = tmp_path / "decimal.bee"
    source.write_text(calls, encoding="utf-8")
    for cli in frontends:
        result = invoke(cli, source, "run", edition)
        assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED, ""), result
        if edition == "0.37":
            # The last earlier source edition predates these builtins.
            rejected = invoke(cli, source, "check", "0.33")
            assert rejected.returncode and "money_add" in rejected.stderr, rejected


def test_currency_operators_keep_frozen_readers(tmp_path, frontends):
    source = tmp_path / "historic.bee"
    source.write_text(FEES, encoding="utf-8")
    for cli in frontends:
        result = invoke(cli, source, "run", "0.37")
        assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED, ""), result
    # In 0.38 only the reference reader rejects this compiler-generated name.
    reference, standalone = frontends
    result = invoke(reference, source, "check", "0.38")
    assert result.returncode and "E_NAME: money_add was renamed" in result.stderr, result
    result = invoke(standalone, source, "run", "0.38")
    assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED, ""), result
