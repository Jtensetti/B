"""Preserve exact integers through the compiled .NET adapter."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")
def test_csharp_bigint_uses_bee_int_without_rounding(tmp_path):
    module = tmp_path / "Ledger"
    module.mkdir()
    (module / "Ledger.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>', encoding="utf-8")
    (module / "Ledger.cs").write_text("""
using System.Numerics;
public static class Amount {
    public static BigInteger Offset(BigInteger value) => value + 7;
    public static BigInteger? Keep(BigInteger? value) => value;
    public static BigInteger[] Pair(BigInteger value) => new[] { value, -value };
}
""", encoding="utf-8")
    source = tmp_path / "invoice.bee"
    imported = 'use cs:"./Ledger" as ledger\n'
    cmd = [sys.executable, "-m", "b_lang.cli", "run", "--strict", "--edition", "0.39-preview", source]
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root), "B_CACHE_DIR": str(tmp_path / "build-cache")}

    def run(body):
        source.write_text(imported + body, encoding="utf-8")
        return subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)

    huge = 340282366920938463463374607431768211456
    accepted = run(f'''let posted: Int = ledger.Amount.Offset({huge})
let previous: Option[Int] = ledger.Amount.Keep(-{huge})
let parts: List[Int] = ledger.Amount.Pair({huge})
print posted
print previous ?? 0
print ledger.Amount.Keep(none) ?? -17
print parts[0]
print parts[1]
''')
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (
        0, f"{huge + 7}\n{-huge}\n-17\n{huge}\n{-huge}\n", ""), accepted
    for value in ('17.5', '"17"', 'true'):
        bad = run(f"print ledger.Amount.Offset({value})\n")
        assert bad.returncode and not bad.stdout and "expected Int" in bad.stderr, bad
