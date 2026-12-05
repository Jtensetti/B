"""Typed Task<T> results use the same C# bridge as synchronous results."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from contextlib import redirect_stdout

import pytest

from b_lang.compiler import compile_b
from b_lang.runtime import ForeignError
from b_lang.types import BError


pytestmark = pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")
IMPORT = 'use cs:"./Crypto" as lib\n'
APP = IMPORT + """let digest: List[Int] = lib.Hash.Digest([0, 127, 128, 255])
let total: Option[Int] = lib.Hash.Missing()
print lib.Hash.Hex(digest)
print total ?? -1
"""
EXPECTED = hashlib.sha256(bytes([0, 127, 128, 255])).hexdigest().upper() + "\n-1\n"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "source"
    target = root / "Crypto"
    target.mkdir(parents=True)
    (target / "Crypto.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
        '</PropertyGroup></Project>'
    )
    (target / "Hash.cs").write_text("""
using System.Security.Cryptography;

public static class Hash
{
    public static async Task<byte[]> Digest(byte[] data)
    {
        await Task.Yield();
        using var stream = new MemoryStream(data);
        return await SHA256.HashDataAsync(stream);
    }

    public static string Hex(byte[] data) => Convert.ToHexString(data);
    public static Task<int?> Missing() => Task.FromResult<int?>(null);
    public static async Task<int> Fail()
    {
        await Task.Yield();
        throw new FormatException("bad digest");
    }
    public static Task Untyped() => Task.CompletedTask;
    public static Task<object> Unknown() => Task.FromResult<object>(1);
}
""")
    return root


def test_task_results_and_errors_are_typed(project, monkeypatch):
    monkeypatch.setenv("B_PROGRAM_DIR", str(project))
    out = io.StringIO()
    with redirect_stdout(out):
        exec(compile_b(APP, strict=True).code, {"__name__": "__b_test__"})
    assert out.getvalue() == EXPECTED
    with pytest.raises(ForeignError, match="FormatException: bad digest"):
        exec(compile_b(IMPORT + "print lib.Hash.Fail()\n", strict=True).code, {"__name__": "__b_test__"})
    for method in ("Untyped", "Unknown"):
        with pytest.raises(BError, match=rf"Hash\.{method} is not a function B can type"):
            compile_b(IMPORT + f"print lib.Hash.{method}()\n", strict=True)
    with pytest.raises(BError, match=r"expected List\[Int\], got Text"):
        compile_b(IMPORT + 'print lib.Hash.Digest("abc")\n', strict=True)


def test_preview_hive_awaits_tasks_without_dotnet_sdk(project, tmp_path):
    from b_lang import native

    if sys.platform != "linux" or not shutil.which("go"):
        pytest.skip("requires the Linux Hive builder and Go")
    pytest.importorskip("PyInstaller")
    source = project / "app.bee"
    source.write_text(APP)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    engine = native.engine()
    hive = tmp_path / "delivery.hive"
    build = [sys.executable, "-m", "b_lang.cli", "build", source, "--strict", "--target", "hive", "-o", hive]
    frozen = subprocess.run([*build, "--edition", "0.38"], cwd=project, env=env,
                            capture_output=True, timeout=180)
    assert frozen.returncode and b"Hash.Digest" in frozen.stderr and not hive.exists()
    subprocess.run([*build, "--edition", "0.39-preview"], cwd=project, env=env,
                   check=True, timeout=180)
    shutil.rmtree(project)
    result = subprocess.run(
        [engine, "run", hive], cwd=tmp_path,
        env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")},
        capture_output=True, timeout=60, check=True,
    )
    assert result.stdout == EXPECTED.encode() and not result.stderr
