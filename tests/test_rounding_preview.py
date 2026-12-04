"""The opt-in preview closes the rounding type gap without changing 0.38."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import native
from b_lang.types import BError


PREVIEW = "0.39-preview"
ROUNDING = """\
fn bucket(value: Int, places: Int) -> Int = round_number(value, places)
fn fractional(value: Float, places: Int) -> Float = round_number(value, places)
let implicit = round_number(25, -1)
let widening: Float = round_number(25, -1)
print write_typed_json(implicit)
print widening
print bucket(15, -1)
print bucket(25, -1)
print bucket(-15, -1)
print bucket(-25, -1)
print bucket(900719925474099315, -1)
print bucket(17, 1000000000000000000000000)
print bucket(17, -1000000000000000000000000)
print fractional(17.25, 1)
"""
EXPECTED = "20\n20.0\n20\n20\n-20\n-20\n900719925474099320\n17\n0\n17.2\n"


@pytest.fixture(scope="module")
def frontends():
    try:
        engine = native.engine()
    except BError as error:
        if error.code != "E_BACKEND" or "Install bvm" not in str(error):
            raise
        pytest.skip(str(error))
    return ([sys.executable, "-m", "b_lang.cli"], [engine])


def invoke(command, source, action, edition=PREVIEW, *extra):
    return subprocess.run([*command, action, source, "--edition", edition, *extra],
                          capture_output=True, text=True, timeout=30)


def test_preview_preserves_integer_precision_and_type(tmp_path, frontends):
    path = tmp_path / "round.bee"
    path.write_text(ROUNDING, encoding="utf-8")
    for command in frontends:
        run = invoke(command, path, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, EXPECTED, ""), run


@pytest.mark.parametrize("expr", ['round_number("no", -1)', "round_number(17, 1.5)"])
def test_preview_rejects_bad_types(tmp_path, frontends, expr):
    path = tmp_path / "reject.bee"
    path.write_text(f"print {expr}\n", encoding="utf-8")
    for command in frontends:
        result = invoke(command, path, "check")
        assert result.returncode == 1 and "E_TYPE:" in result.stderr, result


def test_preview_hive_and_archived_038_keep_independent_meanings(tmp_path, frontends):
    reference, engine = frontends
    source = tmp_path / "round.bee"
    old_hive, new_hive = tmp_path / "old.hive", tmp_path / "new.hive"
    source.write_text("let rounded = round_number(25, -1)\nprint write_typed_json(rounded)\n", encoding="utf-8")
    for edition, output in [("0.38", old_hive), (PREVIEW, new_hive)]:
        built = invoke(reference, source, "build", edition, "--target", "hive", "-o", output)
        assert built.returncode == 0, built
    for edition, output in [("0.38", old_hive), (PREVIEW, new_hive)]:
        inspected = subprocess.check_output([*engine, "inspect", output], text=True, timeout=30)
        assert json.loads(inspected)["edition"] == edition
    source.unlink()
    outputs = [subprocess.run([*engine, "run", artifact], capture_output=True, text=True,
                              timeout=30) for artifact in (old_hive, new_hive)]
    assert [(r.returncode, r.stdout, r.stderr) for r in outputs] == [
        (0, "20\n", ""), (0, "20\n", ""),
    ]

@pytest.mark.parametrize("value, accepted", [(25, True), (8999999999999999, False)])
def test_preview_js_checks_the_exact_integer_range(tmp_path, value, accepted):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to check the JS target")
    source, output = tmp_path / "round.bee", tmp_path / "round.cjs"
    places = -1 if accepted else -16
    source.write_text(f"let rounded: Int = round_number({value}, {places})\nprint rounded\n", encoding="utf-8")
    reference = [sys.executable, "-m", "b_lang.cli"]
    built = invoke(reference, source, "build", PREVIEW, "--target", "js", "-o", output)
    assert built.returncode == 0, built
    run = subprocess.run([node, output], capture_output=True, text=True, timeout=30)
    if accepted:
        assert (run.returncode, run.stdout, run.stderr) == (0, "20\n", ""), run
    else:
        assert run.returncode and "Int outside JavaScript exact range" in run.stderr, run


@pytest.mark.parametrize("source_text, expected", [
    ("print 1\n", "1\n"),
    ("let n: Int = round_number(25, -1)\nprint n\n", "20\n"),
])
def test_preview_python_artifact_runs_with_current_runtime(tmp_path, source_text, expected):
    source, output = tmp_path / "round.bee", tmp_path / "round.py"
    source.write_text(source_text, encoding="utf-8")
    built = invoke([sys.executable, "-m", "b_lang.cli"], source, "build",
                   PREVIEW, "--target", "py", "-o", output)
    assert built.returncode == 0, built
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, output], cwd=tmp_path,
                            env={**os.environ, "PYTHONPATH": str(root)}, capture_output=True,
                            text=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_preview_json_agrees_with_or_without_a_target_type(tmp_path, frontends):
    path = tmp_path / "json.bee"
    path.write_text(
        "fn count(values: List[Int]) -> Int = tally(values)\n"
        'print read_json("[2,3]")\n'
        r'let row = read_json("{\"z\":[true,null],\"id\":9007199254740993}")' "\n"
        "print row\n"
        'let checked: List[Int] = read_json("[4,5]")\n'
        "print write_typed_json(checked)\n"
        'print count(read_json("[1,2,3]"))\n',
        encoding="utf-8",
    )
    expected = "[2, 3]\n{'z': [True, None], 'id': 9007199254740993}\n[4, 5]\n3\n"
    for command in frontends:
        run = invoke(command, path, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
    frozen = invoke(frontends[1], path, "check", "0.38")
    assert frozen.returncode == 1 and "needs one input and a target type" in frozen.stderr


@pytest.mark.parametrize("expr, diagnostic", [
    ("read_json()", "E_ARITY:"),
    ('read_json("1", "2")', "E_ARITY:"),
    ("read_json(42)", "E_TYPE:"),
])
def test_preview_json_check_agrees_on_bad_calls(tmp_path, frontends, expr, diagnostic):
    path = tmp_path / "bad-json-call.bee"
    path.write_text(f"print {expr}\n", encoding="utf-8")
    for command in frontends:
        checked = invoke(command, path, "check")
        assert checked.returncode == 1 and not checked.stdout and diagnostic in checked.stderr, checked


def test_preview_json_type_annotation_still_checks_the_decoded_value(tmp_path, frontends):
    path = tmp_path / "bad-json-boundary.bee"
    path.write_text('let value: List[Int] = read_json("[1.2]")\nprint value\n', encoding="utf-8")
    for command in frontends:
        checked = invoke(command, path, "check")
        run = invoke(command, path, "run")
        assert checked.returncode == 0, checked
        assert run.returncode == 1 and not run.stdout and "expected int" in run.stderr.lower(), run


def test_preview_json_runs_from_hive_without_source(tmp_path, frontends):
    source = tmp_path / "json.bee"
    source.write_text('print read_json("[2,3]")\n', encoding="utf-8")
    outputs = [tmp_path / f"json-{i}.hive" for i in range(len(frontends))]
    for command, output in zip(frontends, outputs, strict=True):
        built = invoke(command, source, "build", PREVIEW, "--target", "hive", "-o", output)
        assert built.returncode == 0, built
    source.unlink()
    engine = frontends[1]
    for output in outputs:
        run = subprocess.run([*engine, "run", output], capture_output=True, text=True, timeout=30)
        assert (run.returncode, run.stdout, run.stderr) == (0, "[2, 3]\n", ""), run


@pytest.mark.parametrize("program", [
    'let value = read_json("[2,3]")\nprint write_typed_json(value)\n',
    'let value: Any = read_json("[2,3]")\nprint write_typed_json(value)\n',
    'fn encode(value: Any) -> Text = write_typed_json(value)\nprint encode(3)\n',
])
def test_preview_typed_json_output_rejects_any_before_build(tmp_path, frontends, program):
    source, hive = tmp_path / "bad-output.bee", tmp_path / "bad-output.hive"
    source.write_text(program, encoding="utf-8")
    for command in frontends:
        for action, extra in (("check", ()), ("build", ("--target", "hive", "-o", hive))):
            result = invoke(command, source, action, PREVIEW, *extra)
            assert result.returncode == 1 and not result.stdout, result
            assert "E_TYPE:" in result.stderr and "needs a typed value, got Any" in result.stderr, result
            assert not hive.exists()


def test_preview_keeps_the_dynamic_json_writer_and_typed_output(tmp_path, frontends):
    source = tmp_path / "output.bee"
    source.write_text(
        'let value = read_json("[2,3]")\nprint write_json(value)\n'
        'let verified: List[Int] = read_json("[4,5]")\nprint write_typed_json(verified)\n',
        encoding="utf-8",
    )
    for command in frontends:
        run = invoke(command, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, "[2,3]\n[4, 5]\n", ""), run


def test_preview_output_restriction_does_not_change_frozen_native_038(tmp_path, frontends):
    source, hive = tmp_path / "old-output.bee", tmp_path / "old-output.hive"
    source.write_text('let value: Any = read_json("[2,3]")\nprint write_typed_json(value)\n', encoding="utf-8")
    engine = frontends[1]
    result = invoke(engine, source, "build", "0.38", "--target", "hive", "-o", hive)
    assert result.returncode == 0, result
    source.unlink()
    run = subprocess.run([*engine, "run", hive], capture_output=True, text=True, timeout=30)
    assert (run.returncode, run.stdout, run.stderr) == (0, "[2, 3]\n", ""), run
