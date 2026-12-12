"""Dynamic collections use the same binding and guard rules as typed ones."""
import os
from pathlib import Path
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


@pytest.mark.parametrize(
    ("expr", "valid", "invalid"),
    [
        ("[i for i in xs]",
         [('["a",true,null,9007199254740993]', "['a', True, None, 9007199254740993]"),
          ('{"long":1,"2":3}', "['long', '2']"), ('[]', '[]')],
         [(value, "expected collection") for value in ('"ab"', 'false', 'null', '17')]),
        ("{k:v for k,v in xs}",
         [('{"long":1,"2":3}', "{'long': 1, '2': 3}"), ('{}', '{}')],
         [(value, "a list gives one name") for value in ('[]', '[[1,2]]')]),
        ("[i for i in xs where i]", [('[true,false]', '[True]')], [('[true,1]', 'expected bool')]),
        ("{i:1 for i in xs}", [('["a","b"]', "{'a': 1, 'b': 1}")], [('["a",1]', 'expected text')]),
    ],
    ids=["collection", "pairs", "predicate", "key"],
)
def test_dynamic_iteration(tmp_path, frontends, expr, valid, invalid):
    source = tmp_path / "iterate.bee"
    source.write_text(f"let xs = read_json(next_line())\nprint {expr}\nprint next_line()\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def verify(command):
        for payload, expected in valid:
            result = subprocess.run(command, input=f"{payload}\nend\n", capture_output=True,
                                    text=True, timeout=30, env=env)
            assert (result.returncode, result.stdout, result.stderr) == (0, f"{expected}\nend\n", ""), result
        for payload, error in invalid:
            result = subprocess.run(command, input=f"{payload}\nend\n", capture_output=True,
                                    text=True, timeout=30, env=env)
            assert result.returncode and not result.stdout and error in result.stderr.lower(), result

    archives = []
    for i, frontend in enumerate(frontends):
        verify([*frontend, "run", source, "--edition", PREVIEW])
        archive = tmp_path / f"iterate-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    exported = source.with_suffix(".py")
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "py", "-o", exported)
    assert built.returncode == 0, built
    source.unlink()
    verify([frontends[0][0], exported])
    for archive in archives:
        verify([*frontends[1], "run", archive])


@pytest.mark.parametrize("names", ["_b_reserved", "not", "xs", "x,x"])
def test_dynamic_iteration_rejects_bad_binders(tmp_path, frontends, names):
    source = tmp_path / "names.bee"
    source.write_text(f"let xs = read_json(next_line())\nprint [1 for {names} in xs]\n", encoding="utf-8")
    for frontend in frontends:
        bad = invoke(frontend, source, "check")
        assert bad.returncode and "E_NAME:" in bad.stderr, bad


def test_dynamic_iteration_keeps_038_archive_semantics(tmp_path, frontends):
    reference, engine = frontends
    source = tmp_path / "old.bee"
    source.write_text("let xs = read_json(next_line())\nprint [v for k, v in xs]\n", encoding="utf-8")
    old = invoke(engine, source, "check", "0.38")
    assert old.returncode and "needs one input and a target type" in old.stderr, old
    archive = source.with_suffix(".hive")
    sealed = invoke(reference, source, "build", "0.38", "--target", "hive", "-o", archive)
    assert sealed.returncode == 0, sealed
    source.unlink()
    # The archived VM left a second binder empty for a list. Only Preview rejects it.
    result = subprocess.run([*engine, "run", archive], input="[1,2]\n", text=True, capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[None, None]\n", ""), result
