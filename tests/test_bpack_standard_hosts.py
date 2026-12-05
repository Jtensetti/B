"""Programs retain both local and built-in foreign providers after relocation."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import bpack, native


def run_relocated(project, tmp_path, *, edition=None):
    package = tmp_path / "standalone.bpack"
    # Preserve the engine path before removing all toolchains from the child's PATH.
    engine = native.engine()
    bpack.build(project / "main.bee", package, edition=edition)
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


def test_preview_go_binary_data_relocates(tmp_path):
    pytest.importorskip("PyInstaller")
    if not shutil.which("go"):
        pytest.skip("needs Go to seal")
    root = Path(__file__).resolve().parents[1]
    project = tmp_path / "go-project"
    library = project / "binary module"
    library.mkdir(parents=True)
    (library / "go.mod").write_text("module b.test/binary\n\ngo 1.22\n", encoding="utf-8")
    (library / "binary.go").write_text(
        "package binary\n"
        'import ("bytes"; "encoding/hex")\n'
        "func Decode(s string) ([]byte, error) { return hex.DecodeString(s) }\n"
        "func Clone(v []byte) []byte { return bytes.Clone(v) }\n"
        "func Split(v, sep []byte) [][]byte { return bytes.Split(v, sep) }\n"
        "func Packet(v []byte) map[string][]uint8 { return map[string][]uint8{\"packet\": v} }\n"
        "func Unsigned() []uint8 { return []uint8{0,127,128,255} }\n"
        "func Empty() []byte { return []byte{} }\n",
        encoding="utf-8",
    )
    source = project / "main.bee"
    import_ = 'use go:"./binary module" as wire\n'
    cmd = [sys.executable, "-m", "b_lang.cli", "run", str(source), "--strict", "--edition", "0.39-preview"]
    env = {**os.environ, "PYTHONPATH": str(root)}
    source.write_text(import_ + 'let value: List[Int] = wire.Unsigned()\nprint value\n')
    frozen = subprocess.run([*cmd[:-1], "0.38"], cwd=project, env=env, capture_output=True, timeout=90)
    assert frozen.returncode and b"Expected List[Int]" in frozen.stderr and b"AH+A/w==" in frozen.stderr, frozen
    source.write_text(import_ + 'print wire.Packet([256])\n')
    overflow = subprocess.run(cmd, cwd=project, env=env, capture_output=True, timeout=90)
    assert overflow.returncode and not overflow.stdout and b"256" in overflow.stderr, overflow
    source.write_text(
        import_ + 'let octets: List[Int] = wire.Decode("007f80ff")\n'
        'print wire.Unsigned()\nprint wire.Clone(octets)\nprint wire.Split(octets, [128])\n'
        'print write_typed_json(wire.Packet(octets))\nprint wire.Empty()\n'
    )
    expected = '[0, 127, 128, 255]\n[0, 127, 128, 255]\n[[0, 127], [255]]\n{"packet": [0, 127, 128, 255]}\n[]\n'
    assert subprocess.check_output(cmd, cwd=project, env=env, timeout=90, text=True) == expected
    assert run_relocated(project, tmp_path, edition="0.39-preview") == expected
