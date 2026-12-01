import json
import shutil
from pathlib import Path

import pytest

from b_lang.cli import main


def test_inspect_returns_all_variants_of_exact_symbol(capsys):
    assert main(["inspect", "py:b_examples.poly_lib", "--symbol", "describe", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert [(s["name"], s["result"]) for s in result["signatures"]] == [("describe", "Int"), ("describe", "Text")]
    assert result["skipped"] == {} and not result["behavior_proven"]


def test_inspect_curated_python_binding_and_named_reexport(tmp_path, monkeypatch, capsys):
    assert main(["inspect", "py:math", "--symbol", "log", "--json"]) == 0
    row, = json.loads(capsys.readouterr().out)["signatures"]
    assert row["min_arity"] == 1 and row["provenance"] == "curated-builtin"
    pkg = tmp_path / "reexport_probe"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("raise RuntimeError('package executed')\nfrom .core import add as plus\n")
    (pkg / "core.py").write_text("def add(x: int, y: int) -> int: return x + y\n")
    monkeypatch.chdir(tmp_path)
    assert main(["inspect", "py:reexport_probe", "--symbol", "plus", "--json"]) == 0
    row, = json.loads(capsys.readouterr().out)["signatures"]
    assert row["parameters"] == ["Int", "Int"] and row["provenance"] == "py-reexport"


def test_inspect_missing_symbol_diagnoses_absence(capsys):
    assert main(["inspect", "js:semver", "--symbol", "satisf", "--json"]) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == "E_METADATA" and "js:semver.satisf" in error["message"]


@pytest.mark.parametrize(("backend", "directory", "symbol", "params", "expected", "tool"), [
    ("go", "tariff", "Zone", ["Text"], "Int", "go"),
    ("rust", "geo", "road_km", ["Float"] * 4, "Float", "cargo"),
    ("cs", "Tax", "Vat.Rate", ["Text"], "Float", "dotnet"),
])
def test_inspect_task_a_project(tmp_path, monkeypatch, capsys, backend, directory, symbol, params, expected, tool):
    if not shutil.which(tool):
        pytest.skip(f"{tool} toolchain is unavailable")
    libs = Path(__file__).resolve().parents[1] / "experiments" / "sibling" / "task-a" / "libs"
    shutil.copytree(libs / directory, tmp_path / directory, ignore=shutil.ignore_patterns("bin", "obj", "target"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("B_PROGRAM_DIR", raising=False)
    target = f"{backend}:./{directory}"
    assert main(["inspect", target, "--symbol", symbol, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    row, = report["signatures"]
    assert (row["name"], row["parameters"], row["result"]) == (symbol, params, expected)
    assert report["origin"] == str(tmp_path / directory)
    assert not report["behavior_proven"]
    assert main(["inspect", target, "--verify", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "E_USAGE"
