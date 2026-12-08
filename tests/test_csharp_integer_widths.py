"""Exact fixed-width .NET integers, including bit masks above Int64.MaxValue."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")

BODY = """let mask: Int = lib.Bits.Rotate(1, 63)
let parts: List[Int] = lib.Bits.Words(mask, 18446744073709551615)
print parts[0]
print parts[1]
print lib.Bits.Present(none) ?? -1
print lib.Bits.Present(0) ?? -1
print lib.Bits.Word16(65535)
print lib.Bits.Word32(4294967295)
print lib.Bits.Signed8(-128)
"""
EXPECTED = "9223372036854775808\n18446744073709551615\n-1\n0\n65535\n4294967295\n-128\n"


@pytest.fixture
def invoke(tmp_path):
    app = tmp_path / "source"
    lib = app / "Masks"
    lib.mkdir(parents=True)
    (lib / "Masks.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>', encoding="utf-8")
    (lib / "Bits.cs").write_text("""
using System.Numerics;
public static class Bits {
    public static ulong Rotate(ulong value, int offset) => BitOperations.RotateLeft(value, offset);
    public static ulong[] Words(ulong x, ulong y) => new[] { x, y };
    public static ulong? Present(ulong? value) => value;
    public static ushort Word16(ushort value) => value;
    public static uint Word32(uint value) => value;
    public static sbyte Signed8(sbyte value) => value;
}
""", encoding="utf-8")
    source = app / "bits.bee"
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root), "B_CACHE_DIR": str(tmp_path / "build-cache")}

    def call(action, body, *flags, edition="0.39-preview"):
        source.write_text('use cs:"./Masks" as lib\n' + body, encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "b_lang.cli", action, source, "--strict", "--edition", edition, *flags],
            cwd=app, env=env, capture_output=True, text=True, timeout=180)

    return call


def test_csharp_integer_widths(invoke):
    result = invoke("run", BODY)
    assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED, ""), result
    old = invoke("check", BODY, edition="0.38")
    assert old.returncode and "has no function B can type" in old.stderr, old
    wrong_type = invoke("check", "print lib.Bits.Word32(1.5)\n")
    assert wrong_type.returncode and "expected Int" in wrong_type.stderr, wrong_type
    for call in (
        "Rotate(-1, 0)", "Rotate(18446744073709551616, 0)",
        "Word16(-1)", "Word16(65536)", "Word32(4294967296)",
        "Signed8(-129)", "Signed8(128)",
    ):
        rejected = invoke("run", f"print lib.Bits.{call}\n")
        assert rejected.returncode and not rejected.stdout and "JsonException" in rejected.stderr, rejected


@pytest.mark.skipif(sys.platform != "linux" or shutil.which("go") is None, reason="Linux Hive build tools required")
def test_csharp_integer_widths_from_hive(tmp_path, invoke):
    pytest.importorskip("PyInstaller")
    from b_lang import native

    hive = tmp_path / "masks.hive"
    built = invoke("build", BODY, "--target", "hive", "-o", hive)
    assert built.returncode == 0, built
    engine = Path(native.engine()).resolve()
    shutil.rmtree(tmp_path / "source")
    replay = subprocess.run(
        [engine, "run", hive], cwd=tmp_path,
        env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "recipient-cache")},
        capture_output=True, text=True, timeout=120)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, EXPECTED, ""), replay
