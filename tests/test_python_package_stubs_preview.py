"""Preview reads declarations from the same installation as the Python provider."""
import importlib.util
from importlib.machinery import EXTENSION_SUFFIXES
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import discovery, native


ROOT = Path(__file__).resolve().parents[1]


def invoke(source, action="check", *args, edition="0.39-preview"):
    return subprocess.run(
        [sys.executable, "-m", "b_lang.cli", action, source, "--strict", "--edition", edition, *args],
        cwd=source.parent, env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True, timeout=180,
    )


@pytest.mark.parametrize("layout", ["direct", "directory", "external"])
def test_preview_binary_metadata_does_not_load_the_extension(tmp_path, monkeypatch, layout):
    name = "bee_binary_probe"
    # Invalid executable content makes an accidental initialization observable.
    (tmp_path / (name + EXTENSION_SUFFIXES[0])).write_bytes(b"not an executable")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(discovery, "ALLOW_PYTHON_STUB_DISCOVERY", True)
    assert discovery.inspect_python(name).source_kind == "binary-or-namespace"
    path = {
        "direct": tmp_path / (name + ".pyi"),
        "directory": tmp_path / name / "__init__.pyi",
        "external": tmp_path / (name + "-stubs") / "__init__.pyi",
    }[layout]
    path.parent.mkdir(exist_ok=True)
    path.write_text('''
from typing import Union
def hash_text(value: bytes | str, seed: int = 0) -> int: ...
def decode(value: "Union[str, bytes, bytearray]") -> str: ...
def binary(value: bytes) -> str: ...
def mixed(value: str | int) -> str: ...
def nested(value: list[str | bytes]) -> str: ...
def returns_binary(value: str) -> bytes: ...
def mixed_result(value: str) -> str | bytes: ...
''')
    found = discovery.inspect_python(name)
    assert found.source == str(path)
    assert set(found.signatures) == {"hash_text", "decode"}
    assert tuple(map(str, found.signatures["hash_text"].params)) == ("Text", "Int")
    assert found.signatures["hash_text"].required == 1
    assert name not in sys.modules


def test_preview_requires_the_runtime_and_does_not_borrow_a_shadowed_stub(tmp_path, monkeypatch):
    first, second = tmp_path / "earlier", tmp_path / "later"
    first.mkdir()
    second.mkdir()
    name = "bee_shadowed_probe"
    stubs = second / (name + "-stubs")
    stubs.mkdir()
    (stubs / "__init__.pyi").write_text("def f(x: str) -> bool: ...")
    monkeypatch.syspath_prepend(str(second))
    monkeypatch.syspath_prepend(str(first))
    monkeypatch.setattr(discovery, "ALLOW_PYTHON_STUB_DISCOVERY", True)
    assert discovery.inspect_python(name).source_kind == "unavailable"
    (second / (name + ".py")).write_text("def f(x): return True")
    (first / (name + ".py")).write_text("def f(x): return 'earlier'")
    assert not discovery.inspect_python(name).signatures
    adjacent = first / (name + ".pyi")
    adjacent.write_text("def f(x: str) -> str: ...")
    local = first / (name + "-stubs")
    local.mkdir()
    (local / "__init__.pyi").write_text("def f(x: str) -> bool: ...")
    assert discovery.inspect_python(name).source == str(adjacent)


def test_preview_external_stubs_preserve_reexports_and_check_both_directions(tmp_path):
    package = tmp_path / "bee_pkg_probe"
    stubs = tmp_path / "bee_pkg_probe-stubs"
    package.mkdir()
    stubs.mkdir()
    (package / "__init__.py").write_text(
        'from pathlib import Path\nPath("initialized").touch()\nfrom .tools import clean as trim\n')
    (package / "tools.py").write_text("def clean(value): return value.strip() if value else 5\n")
    (stubs / "__init__.pyi").write_text("from .tools import clean as trim\n")
    (stubs / "tools.pyi").write_text("def clean(value: str | bytes) -> str: ...\n")
    source = tmp_path / "client.bee"
    prefix = "use py:bee_pkg_probe as p\n"
    source.write_text(prefix + 'print p.trim("  bee  ")\n')
    checked = invoke(source)
    assert checked.returncode == 0 and b"py:bee_pkg_probe.trim" in checked.stdout, checked
    previous = invoke(source, edition="0.38")
    assert previous.returncode and b"W_UNCHECKED_FOREIGN" in previous.stderr, previous
    assert not (tmp_path / "initialized").exists()
    ran = invoke(source, "run")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, b"bee\n", b""), ran
    source.write_text(prefix + "print p.trim(42)\n")
    wrong_arg = invoke(source)
    assert wrong_arg.returncode and b"expected Text, got Int" in wrong_arg.stderr, wrong_arg
    source.write_text(prefix + 'print p.trim("")\n')
    wrong_result = invoke(source, "run")
    assert wrong_result.returncode and b"Text" in wrong_result.stderr, wrong_result


def test_real_cmath_extension_with_sibling_stub_in_relocated_hive(tmp_path):
    spec = importlib.util.find_spec("cmath")
    if not spec or not spec.origin or not spec.origin.endswith(tuple(EXTENSION_SUFFIXES)):
        pytest.skip("This Python distribution does not ship cmath as a separate extension")
    project = tmp_path / "project"
    package = project / "bee_extension_probe"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    # Use the interpreter's actual compiled implementation with a test stub
    # describing only the supported real-valued input to cmath.isfinite.
    shutil.copy2(spec.origin, package)
    (package / "cmath.pyi").write_text("def isfinite(number: float, /) -> bool: ...\n")
    source = project / "main.bee"
    prefix = "use py:bee_extension_probe.cmath as c\n"
    source.write_text(prefix + 'print c.isfinite("bad")\n')
    invalid = invoke(source)
    assert invalid.returncode and b"expected Float, got Text" in invalid.stderr, invalid
    source.write_text(prefix + "print c.isfinite(1.0)\n")
    previous = invoke(source, edition="0.38")
    assert previous.returncode and b"W_UNCHECKED_FOREIGN" in previous.stderr, previous
    ran = invoke(source, "run")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, b"True\n", b""), ran
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "app.hive"
    built = invoke(source, "build", "--target", "hive", "-o", hive)
    assert built.returncode == 0, built
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    recipient = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        recipient["SystemRoot"] = os.environ["SystemRoot"]
    replay = subprocess.run([engine, "run", hive], cwd=tmp_path, env=recipient, capture_output=True, timeout=60)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, b"True\n", b""), replay


def test_published_psutil_and_mmh3_wheels(tmp_path):
    """Optional integration with actual wheel declarations, without network installation."""
    from importlib.metadata import PackageNotFoundError, distribution

    for name in ("psutil", "types-psutil", "mmh3"):
        try:
            distribution(name)
        except PackageNotFoundError:
            pytest.skip(f"Install the Python wheels from docs/interop-extension.md (missing {name})")
    source = tmp_path / "main.bee"
    imports = "use py:psutil as system\nuse py:mmh3 as hash\n"
    source.write_text(imports + 'print system.pid_exists(-1)\nprint hash.hash("räksmörgås", 13)\n', encoding="utf-8")
    checked = invoke(source)
    assert checked.returncode == 0, checked
    assert b"py:psutil.pid_exists (pyi)" in checked.stdout and b"py:mmh3.hash (pyi)" in checked.stdout
    ran = invoke(source, "run")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, b"False\n1569626065\n", b""), ran
    for call, message in (
        ('system.pid_exists("bad")', b"expected Int, got Text"),
        ("hash.hash(13)", b"expected Text, got Int"),
        ('hash.hash_bytes("bee")', b"W_UNCHECKED_FOREIGN"),
    ):
        source.write_text(imports + f"print {call}\n")
        invalid = invoke(source)
        assert invalid.returncode and message in invalid.stderr, invalid
