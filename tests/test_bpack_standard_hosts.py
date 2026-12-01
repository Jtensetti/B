"""Programs retain both local and built-in foreign providers after relocation."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest

from b_lang import bpack, native


def run_relocated(project, tmp_path):
    package = tmp_path / "standalone.bpack"
    # Preserve the engine path before removing all toolchains from the child's PATH.
    engine = native.engine()
    bpack.build(project / "main.bee", package)
    shutil.rmtree(project)
    empty = tmp_path / "empty"
    empty.mkdir()
    env = {**os.environ, "PATH": str(empty), "BPACK_CACHE": str(tmp_path / "cache"),
           "DOTNET_ROOT": str(empty), "DOTNET_STARTUP_HOOKS": str(empty / "nonexistent.dll")}
    return subprocess.check_output([engine, "run", str(package)], cwd=empty, env=env, text=True, timeout=180)


def test_go_stdlib_and_local_module_with_spaces(tmp_path, monkeypatch):
    pytest.importorskip("PyInstaller")
    if not shutil.which("go"):
        pytest.skip("needs Go to seal")
    project = tmp_path / "go-project"
    library = project / "space go"
    library.mkdir(parents=True)
    (library / "go.mod").write_text("module b.test/scale\n\ngo 1.22\n", encoding="utf-8")
    (library / "scale.go").write_text("package scale\nfunc Double(x int) int { return x * 2 }\n", encoding="utf-8")
    (project / "main.bee").write_text('use go:strings as s\nuse go:"./space go" as l\n'
                                      'print s.ToUpper("kiwi")\nprint l.Double(7)\n', encoding="utf-8")
    monkeypatch.setenv("B_PROGRAM_DIR", str(tmp_path / "unrelated"))
    assert run_relocated(project, tmp_path) == "KIWI\n14\n"
    assert os.environ["B_PROGRAM_DIR"] == str(tmp_path / "unrelated")


def test_registered_rust_and_dotnet_hosts(tmp_path):
    pytest.importorskip("PyInstaller")
    if any(shutil.which(tool) is None for tool in ("cargo", "dotnet", "go")):
        pytest.skip("needs Rust, .NET and the B engine builder")
    project = tmp_path / "core"
    project.mkdir()
    (project / "main.bee").write_text('use net:System.Math as m\nuse rs:std.str as s\n'
                                      'print m.Abs(-8.5)\nprint s.len_bytes("å")\n', encoding="utf-8")
    assert run_relocated(project, tmp_path) == "8.5\n2\n"
