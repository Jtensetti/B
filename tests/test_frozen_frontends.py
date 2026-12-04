"""Protect frozen frontends while making disagreements visible for the next edition."""
from pathlib import Path
import subprocess
import sys

import pytest

from b_lang import editions, native
from b_lang.types import BError


ROOT = Path(__file__).resolve().parents[1]
EDITION = "0.38"
TARGETS = (None, "Int", "Float", "Text", "List[Int]")
EXPRESSIONS = {
    "round-int": ("round_number(17)", ""),
    "round-float": ("round_number(17.25)", ""),
    "round-negative": ("round_number(17, -1)", ""),
    "round-positive": ("round_number(17, 1)", ""),
    "round-computed": ("round_number(17, p)", "let p: Int = -1\n"),
    "json-array": ('read_json("[2,3]")', ""),
    "json-number": ('read_json("17")', ""),
    "json-text": (r'read_json("\"bee\"")', ""),
}

# These are frozen mismatches, not passing parity examples. A new source
# edition should agree on these decisions before claiming parity.
KNOWN = {
    ("round-negative", "Int"): (False, True),
    ("round-positive", "Int"): (False, True),
    ("round-computed", "Int"): (False, True),
    ("json-array", None): (True, False),
    ("json-number", None): (True, False),
    ("json-text", None): (True, False),
}


@pytest.fixture(scope="module")
def frontends():
    try:
        binary = native.engine()
    except BError as error:
        if error.code != "E_BACKEND" or "Install bvm" not in str(error):
            raise
        pytest.skip(str(error))
    with editions.host_reader(EDITION) as archived:
        reference = [
            sys.executable, "-I", ROOT / "b_lang" / "edition_worker.py",
            archived,
        ]

        def invoke(path):
            reference_result = subprocess.run(
                [*reference, path, EDITION, "cli", "check", path, "--strict"],
                capture_output=True, text=True, timeout=30)
            standalone = subprocess.run(
                [binary, "check", path, "--edition", EDITION],
                capture_output=True, text=True, timeout=30)
            return reference_result, standalone

        yield invoke


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name", EXPRESSIONS)
def test_frozen_038_rounding_and_json_acceptance(tmp_path, frontends, name, target):
    expr, prelude = EXPRESSIONS[name]
    source = tmp_path / "check.bee"
    body = f"print {expr}\n" if target is None else f"let out: {target} = {expr}\nprint out\n"
    source.write_text(prelude + body)
    results = frontends(source)
    accepted = tuple(result.returncode == 0 for result in results)
    for result in results:
        if result.returncode:
            assert "E_TYPE" in result.stderr, result.stderr
    known = KNOWN.get((name, target))
    if known is None:
        assert accepted[0] == accepted[1], (prelude + body, results)
    else:
        assert accepted == known, (prelude + body, results)
