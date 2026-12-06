"""Typed Python coroutines retain their result and errors in relocated Hive."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import native


ROOT = Path(__file__).resolve().parents[1]
APP = """use py:async_invoice_provider as p
foreign p.total(Text) -> Option[Int] on LookupError
let total: Int = p.total("SE") ?? -1
print total
print p.total("unknown") ?? -1
print p.sync()
"""
PROVIDER = """import asyncio

async def total(region: str) -> int:
    await asyncio.sleep(0)
    if region == "SE":
        return 1250
    raise KeyError(region)

async def bad() -> int:
    await asyncio.sleep(0)
    return "wrong"

async def uncaught() -> int:
    await asyncio.sleep(0)
    raise ValueError("unhandled invoice")

def sync() -> str:
    return "unchanged"
"""


@pytest.fixture
def project(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "async_invoice_provider.py").write_text(PROVIDER)
    app = source / "app.bee"
    app.write_text(APP)
    return app


def invoke(app, action, edition="0.39-preview", *flags):
    return subprocess.run(
        [sys.executable, "-m", "b_lang.cli", action, app, "--edition", edition, "--strict", *flags],
        env={**os.environ, "PYTHONPATH": str(ROOT)}, cwd=app.parent,
        capture_output=True, text=True, timeout=180,
    )


def test_python_coroutine_discovery_and_checked_results(project):
    project.write_text('use py:async_invoice_provider as p\nprint p.total("SE")\n')
    old = invoke(project, "check", "0.38")
    assert old.returncode and "W_UNCHECKED_FOREIGN" in old.stderr, old
    discovered = invoke(project, "run")
    assert (discovered.returncode, discovered.stdout, discovered.stderr) == (0, "1250\n", ""), discovered
    project.write_text(APP)
    preview = invoke(project, "run")
    assert (preview.returncode, preview.stdout, preview.stderr) == (0, "1250\n-1\nunchanged\n", ""), preview

    for source, diagnostic in (
        ("print p.total(1)", "expected Text"),
        ("print p.bad()", "Expected Int"),
        ("print p.uncaught()", "unhandled invoice"),
    ):
        project.write_text(f"use py:async_invoice_provider as p\n{source}\n")
        invalid = invoke(project, "run")
        assert invalid.returncode and not invalid.stdout and diagnostic in invalid.stderr, invalid


def test_sealed_python_coroutine_replays_without_source(project, tmp_path):
    if sys.platform != "linux" or not shutil.which("go"):
        pytest.skip("requires the Linux Hive builder and Go")
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "invoice.hive"
    sealed = invoke(project, "build", "0.39-preview", "--target", "hive", "-o", hive)
    assert sealed.returncode == 0, sealed
    shutil.rmtree(project.parent)
    run = subprocess.run(
        [native.engine(), "run", hive], cwd=tmp_path, env={
            "PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache"),
        }, text=True, capture_output=True, timeout=60,
    )
    assert (run.returncode, run.stdout, run.stderr) == (0, "1250\n-1\nunchanged\n", ""), run


def test_python_coroutine_bridge_does_not_nest_an_event_loop():
    import asyncio

    from b_lang.pyasync import py_preview_call
    from b_lang.runtime import BBoundaryError

    async def lookup():
        return 1250

    async def inside_loop():
        with pytest.raises(BBoundaryError, match="already running event loop"):
            py_preview_call(lookup)

    asyncio.run(inside_loop())


def test_synchronous_apis_receive_actual_modules_and_functions(project, tmp_path):
    project.write_text("""use py:async_invoice_provider as p
use py:math as maths
use py:inspect as inspection
foreign inspection.ismodule(Any) -> Bool
foreign inspection.iscoroutinefunction(Any) -> Bool
print inspection.ismodule(maths)
print inspection.ismodule(p)
print inspection.iscoroutinefunction(p.total)
print p.total("SE")
""", encoding="utf-8")
    expected = "True\nTrue\nTrue\n1250\n"
    direct = invoke(project, "run")
    assert (direct.returncode, direct.stdout, direct.stderr) == (0, expected, ""), direct

    generated = project.parent / "generated.py"
    built = invoke(project, "build", "0.39-preview", "--target", "py", "-o", generated)
    assert built.returncode == 0, built
    exported = subprocess.run([sys.executable, generated], cwd=project.parent,
                              env={**os.environ, "PYTHONPATH": str(ROOT)},
                              capture_output=True, text=True, timeout=30)
    assert (exported.returncode, exported.stdout, exported.stderr) == (0, expected, ""), exported

    if sys.platform != "linux" or not shutil.which("go"):
        return
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "identity.hive"
    sealed = invoke(project, "build", "0.39-preview", "--target", "hive", "-o", hive)
    assert sealed.returncode == 0, sealed
    shutil.rmtree(project.parent)
    restored = subprocess.run([native.engine(), "run", hive], cwd=tmp_path,
                              env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")},
                              capture_output=True, text=True, timeout=60)
    assert (restored.returncode, restored.stdout, restored.stderr) == (0, expected, ""), restored
