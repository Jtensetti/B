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

# Columns follow TARGETS. Strings are stdout without its final newline.
# TYPE is a compile-time rejection; BOUNDARY is an accepted program that
# rejects the decoded value at runtime. Pairs distinguish reference/native.
TYPE, BOUNDARY = object(), object()
EXPECTED = {
    "round-int": ("17", "17", "17.0", TYPE, TYPE),
    "round-float": ("17", "17", "17.0", TYPE, TYPE),
    "round-negative": ("20", (TYPE, "20"), "20.0", TYPE, TYPE),
    "round-positive": ("17", (TYPE, "17"), "17.0", TYPE, TYPE),
    "round-computed": ("20", (TYPE, "20"), "20.0", TYPE, TYPE),
    "json-array": (("[2, 3]", TYPE), BOUNDARY, BOUNDARY, BOUNDARY, "[2, 3]"),
    "json-number": (("17", TYPE), "17", "17.0", BOUNDARY, BOUNDARY),
    "json-text": (("bee", TYPE), BOUNDARY, BOUNDARY, "bee", BOUNDARY),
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

        def invoke(path, action, backend):
            if backend == "reference":
                extra = ["--strict"] if action == "check" else []
                command = [*reference, path, EDITION, "cli", action, path, *extra]
            else:
                command = [binary, action, path, "--edition", EDITION]
            return subprocess.run(command, input="", capture_output=True, text=True, timeout=30)

        yield invoke


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name", EXPRESSIONS)
def test_frozen_038_rounding_and_json_outcomes(tmp_path, frontends, name, target):
    expr, prelude = EXPRESSIONS[name]
    source = tmp_path / "check.bee"
    body = f"print {expr}\n" if target is None else f"let out: {target} = {expr}\nprint out\n"
    source.write_text(prelude + body, encoding="utf-8")
    row = EXPECTED[name][TARGETS.index(target)]
    outcomes = row if isinstance(row, tuple) else (row, row)
    for backend, expected in zip(("reference", "native"), outcomes):
        checked = frontends(source, "check", backend)
        if expected is TYPE:
            assert checked.returncode == 1 and "E_TYPE:" in checked.stderr, (backend, checked)
            continue
        assert checked.returncode == 0, (backend, checked)
        executed = frontends(source, "run", backend)
        if expected is BOUNDARY:
            diagnostic = (f"Expected {target} at boundary" if backend == "reference"
                          else f"E_TYPE: expected {target}")
            assert (executed.returncode, executed.stdout) == (1, ""), (backend, executed)
            assert diagnostic in executed.stderr, (backend, executed)
        else:
            assert (executed.returncode, executed.stdout, executed.stderr) == (
                0, expected + "\n", ""
            ), (backend, executed)
