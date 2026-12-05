"""C# byte[] agrees with its reflected List[Int] signature."""
from __future__ import annotations

import io
import shutil
from contextlib import redirect_stdout

import pytest

from b_lang.compiler import compile_b
from b_lang.runtime import ForeignError

pytestmark = pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")


@pytest.fixture(scope="module")
def byte_project(tmp_path_factory):
    root = tmp_path_factory.mktemp("csbytes")
    target = root / "Data"
    target.mkdir()
    (target / "Data.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
        '</PropertyGroup></Project>'
    )
    (target / "Hex.cs").write_text(
        'public static class Hex {\n'
        '  public static byte[] Decode(string text) => Convert.FromHexString(text);\n'
        '  public static string Encode(byte[] data) => Convert.ToHexString(data);\n'
        '  public static byte[][] RoundTrip(byte[][] blocks) => blocks;\n'
        '}'
    )
    return root


def run(byte_project, monkeypatch, source):
    monkeypatch.setenv("B_PROGRAM_DIR", str(byte_project))
    program = compile_b('use cs:"./Data" as data\n' + source, strict=True)
    out = io.StringIO()
    with redirect_stdout(out):
        exec(program.code, {"__name__": "__b_test__"})
    return out.getvalue().splitlines()


def test_byte_arrays_round_trip_using_real_dotnet_hex(byte_project, monkeypatch):
    assert run(byte_project, monkeypatch, '''
let bytes: List[Int] = data.Hex.Decode("007F80FF")
let empty: List[Int] = []
let blocks: List[List[Int]] = [bytes, empty]
print to_json(bytes)
print data.Hex.Encode(bytes)
print to_json(data.Hex.Decode(""))
print to_json(data.Hex.RoundTrip(blocks))
''') == ["[0, 127, 128, 255]", "007F80FF", "[]", "[[0, 127, 128, 255], []]"]


@pytest.mark.parametrize("value", [-1, 256])
def test_byte_array_rejects_out_of_range_input(byte_project, monkeypatch, value):
    with pytest.raises(ForeignError, match="Byte at index 1 must be an integer from 0 to 255"):
        run(byte_project, monkeypatch, f"print data.Hex.Encode([0, {value}])\n")


def test_preview_hive_replays_csharp_bytes_without_sdk(byte_project, tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    from b_lang import native

    if sys.platform != "linux" or not shutil.which("go"):
        pytest.skip("requires the Linux Hive builder and Go")
    pytest.importorskip("PyInstaller")
    source_root = tmp_path / "source"
    shutil.copytree(byte_project / "Data", source_root / "Data",
                    ignore=shutil.ignore_patterns("bin", "obj"))
    source = source_root / "main.bee"
    source.write_text(
        'use cs:"./Data" as data\n'
        'let bytes: List[Int] = data.Hex.Decode("007F80FF")\n'
        'print write_typed_json(bytes)\nprint data.Hex.Encode(bytes)\n'
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    engine = native.engine()
    hive = tmp_path / "delivery.hive"
    subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", source, "--strict", "--edition",
         "0.39-preview", "--target", "hive", "-o", hive],
        cwd=source_root, env=env, check=True, timeout=180,
    )
    shutil.rmtree(source_root)
    result = subprocess.run(
        [engine, "run", hive], cwd=tmp_path,
        env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")},
        capture_output=True, timeout=60, check=True,
    )
    assert result.stdout == b"[0, 127, 128, 255]\n007F80FF\n"
