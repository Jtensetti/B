import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import cabi, native
from b_lang.types import BError


ROOT = Path(__file__).resolve().parents[1]
C_SOURCE = """#include <stdint.h>
int32_t scaled(int32_t x) { return x * 3; }
double ratio(double x) { return x / 2.0; }
int64_t answer(void) { return 42; }
_Bool enabled(_Bool x) { return !x; }
"""
MANIFEST = """library = "{library}"

[functions.scale]
symbol = "scaled"
args = ["i32"]
returns = "i32"

[functions.ratio]
args = ["f64"]
returns = "f64"

[functions.answer]
args = []
returns = "i64"

[functions.enabled]
args = ["bool"]
returns = "bool"
"""
BEE = """use py:rates as c
print c.scale(7)
print c.ratio(5.0)
print c.answer()
print c.enabled(false)
"""


def build_case(project, *, compiler="cc", nested=False):
    if sys.platform not in ("linux", "darwin") or not shutil.which(compiler):
        pytest.skip(f"fixture needs POSIX and {compiler}")
    project.mkdir()
    original = project / "supplier"
    original.mkdir()
    fixture = "sample.c" if compiler == "cc" else "sample.cpp"
    code = C_SOURCE if compiler == "cc" else (
        '#include <stdint.h>\nextern "C" {\n' +
        C_SOURCE.replace("#include <stdint.h>\n", "").replace("_Bool", "bool") + "}\n"
    )
    (original / fixture).write_text(code, encoding="utf-8")
    library = "libsample.dylib" if sys.platform == "darwin" else "libsample.so"
    link_flag = "-dynamiclib" if sys.platform == "darwin" else "-shared"
    subprocess.run([compiler, link_flag, "-fPIC", "-o", library, fixture], cwd=original, check=True)
    (original / "rates.toml").write_text(MANIFEST.format(library=library), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    cli = [sys.executable, "-m", "b_lang.cli"]
    if nested:
        (project / "vendor").mkdir()
        (project / "vendor" / "__init__.py").touch()
    provider = "vendor/rates" if nested else "rates"
    subprocess.run([*cli, "bind-c", original / "rates.toml", "-o", provider],
                   cwd=project, check=True, env=env)
    shutil.rmtree(original)
    source = BEE.replace("py:rates", "py:vendor.rates") if nested else BEE
    (project / "client.bee").write_text(source, encoding="utf-8")
    return cli, env


@pytest.mark.parametrize("compiler", ["cc", "c++"])
def test_compiled_c_calls_and_type_errors(tmp_path, compiler):
    project = tmp_path / "source"
    cli, env = build_case(project, compiler=compiler)
    result = subprocess.run([*cli, "run", "--edition", "0.38", "--strict", "client.bee"], cwd=project, env=env,
                            check=True, capture_output=True, text=True)
    assert result.stdout == "21\n2.5\n42\nTrue\n"
    client = project / "client.bee"
    lib = next(f for f in (project / "rates").iterdir() if f.suffix in {".so", ".dylib"})
    lib.unlink()
    # Checking typed signatures must not load the native library.
    subprocess.run([*cli, "check", "--edition", "0.38", "--strict", client], cwd=project, check=True, env=env)
    client.write_text('use py:rates as c\nprint c.scale("seven")\n')
    error = subprocess.run([*cli, "check", "--edition", "0.38", "--strict", client], cwd=project, env=env,
                           capture_output=True, text=True)
    assert error.returncode and "E_TYPE" in error.stderr


def test_compiled_c_range_does_not_wrap(tmp_path):
    project = tmp_path / "source"
    cli, env = build_case(project)
    (project / "client.bee").write_text("use py:rates as c\nprint c.scale(2147483648)\n")
    error = subprocess.run([*cli, "run", "--edition", "0.38", "--strict", "client.bee"], cwd=project, env=env,
                           capture_output=True, text=True)
    assert error.returncode and "outside integer range" in error.stderr and not error.stdout


def test_bind_c_does_not_overwrite_or_accept_unsupported_abi(tmp_path):
    lib = tmp_path / "unloaded.so"
    lib.touch()
    manifest = tmp_path / "c.toml"
    manifest.write_text('library = "unloaded.so"\n[functions.f]\nargs = ["ptr"]\nreturns = "i32"\n')
    output = tmp_path / "provider"
    with pytest.raises(BError, match="Unsupported C ABI type"):
        cabi.generate(manifest, output)
    assert not output.exists()
    manifest.write_text(manifest.read_text().replace('"ptr"', '"i32"'))
    output.mkdir()
    with pytest.raises(FileExistsError):
        cabi.generate(manifest, output)
    assert not list(output.iterdir())


@pytest.mark.parametrize("name", ["int", "type", "str", "ValueError"])
def test_bind_c_rejects_names_used_by_python_provider(tmp_path, name):
    (tmp_path / "unloaded.so").touch()
    manifest = tmp_path / "c.toml"
    manifest.write_text(f'library = "unloaded.so"\n[functions.{name}]\nargs = ["i32"]\nreturns = "i32"\n')
    output = tmp_path / "provider"
    with pytest.raises(BError, match="Function name is reserved by the Python provider"):
        cabi.generate(manifest, output)
    assert not output.exists()


@pytest.mark.parametrize("nested", [False, True])
def test_c_library_survives_hive_relocation(tmp_path, nested):
    pytest.importorskip("PyInstaller")
    project = tmp_path / "source"
    cli, env = build_case(project, nested=nested)
    engine = native.engine()
    archive = tmp_path / "delivery.hive"
    subprocess.run([*cli, "build", "client.bee", "--edition", "0.38", "--strict", "--target", "hive", "-o", archive],
                   cwd=project, env={**env, "BVM": str(engine)}, check=True)
    shutil.rmtree(project)
    env = {"PATH": str(tmp_path / "no-tools"), "BPACK_CACHE": str(tmp_path / "fresh-cache")}
    assert subprocess.check_output([engine, "run", archive], cwd=tmp_path, env=env, text=True) == "21\n2.5\n42\nTrue\n"
