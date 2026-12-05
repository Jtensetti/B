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
