"""Public static methods from two .NET namespaces do not share short aliases."""
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from contextlib import redirect_stdout

import pytest

from b_lang.compiler import compile_b
from b_lang.types import BError


pytestmark = pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")
IMPORT = 'use cs:"./Rates" as rates\n'
APP = IMPORT + """let tax: Int = rates.Retail.Invoice.Tax.Whole(100)
let freight: Int = rates.Retail.Freight.Tax.Whole(100)
let note: Text = rates.Tax.InvoiceOnly()
print tax
print freight
print note
"""
EXPECTED = "25\n12\nretail\n"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "source"
    target = root / "Rates"
    target.mkdir(parents=True)
    (target / "Rates.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework>'
        '</PropertyGroup></Project>'
    )
    (target / "Rates.cs").write_text("""
namespace Retail.Invoice {
    public static class Tax {
        public static int Whole(int price) => (int)System.Math.Floor(price * 0.25);
        public static string InvoiceOnly() => "retail";
    }
}
namespace Retail.Freight {
    public static class Tax {
        public static int Whole(int price) => (int)System.Math.Floor(price * 0.12);
    }
}
""")
    return root


def test_csharp_namespaces_resolve_without_choosing_an_ambiguous_short_name(project, monkeypatch):
    monkeypatch.setenv("B_PROGRAM_DIR", str(project))
    out = io.StringIO()
    with redirect_stdout(out):
        exec(compile_b(APP, strict=True).code, {"__name__": "__b_test__"})
    assert out.getvalue() == EXPECTED
    with pytest.raises(BError, match=r"Tax.Whole is not a function B can type"):
        compile_b(IMPORT + 'print rates.Tax.Whole(100)\n', strict=True)
    with pytest.raises(BError, match=r"expected Int, got Text"):
        compile_b(IMPORT + 'print rates.Retail.Invoice.Tax.Whole("wrong")\n', strict=True)


def test_preview_preserves_qualified_csharp_calls_in_a_hive(project, tmp_path):
    from b_lang import native

    if sys.platform != "linux" or not shutil.which("go"):
        pytest.skip("requires the Linux Hive builder and Go")
    pytest.importorskip("PyInstaller")
    source = project / "app.bee"
    source.write_text(APP)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    engine = native.engine()
    hive = tmp_path / "delivery.hive"
    subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", source, "--strict", "--edition",
         "0.39-preview", "--target", "hive", "-o", hive],
        cwd=project, env=env, check=True, timeout=180,
    )
    shutil.rmtree(project)
    result = subprocess.run(
        [engine, "run", hive], cwd=tmp_path,
        env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")},
        capture_output=True, timeout=60, check=True,
    )
    assert result.stdout == EXPECTED.encode() and not result.stderr
