"""One ordinary Bee CLI flow from type checks to native, sealed delivery."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "b_lang.cli"]


def test_native_provider_check_build_and_run(tmp_path):
    def unavailable(reason):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail(reason)
        pytest.skip(reason)

    machine = platform.machine()
    if platform.system() != "Linux" or machine not in ("x86_64", "aarch64"):
        unavailable("direct native fixture targets Linux x86-64 or ARM64")
    if not shutil.which("go") or not shutil.which("cc"):
        unavailable("the normal Bee build needs Go and a C compiler")
    native = Path(f"/lib/{machine}-linux-gnu")
    if not all((native / name).is_file() for name in ("libz.so.1", "libm.so.6")):
        unavailable("fixture requires zlib and glibc libm")
    project = tmp_path / "project"
    project.mkdir()
    docs = Path("/usr/share/doc")
    copyright_files = [docs / name / "copyright" for name in ("zlib1g", "libc6")]
    if not all(path.is_file() for path in copyright_files):
        unavailable("fixture requires the license files for its shared libraries")
    (project / "licenses.txt").write_bytes(b"\n".join(path.read_bytes() for path in copyright_files))
    for alias, file, function, kind, arity in (
        ("compression", "libz.so.1", "zlibCompileFlags", "u64", 0),
        ("maths", "libm.so.6", "hypot", "f64", 2),
    ):
        shutil.copyfile(native / file, project / file)
        (project / f"{alias}.json").write_text(json.dumps({
            "library": file, "license": "licenses.txt",
            "functions": [{"name": function, "symbol": function, "type": kind, "arity": arity}],
        }))
    app = project / "app.bee"
    flags = ["--native-provider", "compression=compression.json", "--native-provider", "maths=maths.json"]
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "bee-cache"),
           "BPACK_CACHE": str(tmp_path / "run-cache")}
    env.pop("BVM", None)
    good = "print maths.hypot(3.0, 4.0)\nprint compression.zlibCompileFlags()\n"
    app.write_text(good.replace("3.0", '"three"'))
    wrong = subprocess.run([*CLI, "check", app, *flags], cwd=project, env=env,
                           capture_output=True, text=True, timeout=120)
    assert wrong.returncode and "E_TYPE" in wrong.stderr, wrong.stderr
    app.write_text(good + "assert maths.hypot(3.0, 4.0) == 6.0\n")
    for action, extra in (
        ("check", []),
        ("build", ["--target", "hive", "-o", str(project / "strict.hive")]),
        ("build", ["--target", "hive", "--self-contained", "-o", str(project / "strict-app")]),
    ):
        rejected = subprocess.run([*CLI, action, app, *flags, "--strict", *extra],
                                  cwd=project, env=env, capture_output=True, text=True, timeout=60)
        assert rejected.returncode and "E_STRICT_UNSUPPORTED" in rejected.stderr, rejected.stderr
    assert not (project / "strict.hive").exists()
    assert not (project / "strict-app").exists()
    app.write_text(good)
    checked = subprocess.run([*CLI, "check", app, *flags], cwd=project, env=env,
                             capture_output=True, text=True, check=True, timeout=60)
    assert "Checked" in checked.stdout
    assert not (project / "app.hive").exists()
    assert not (project / "app").exists()
    hive = tmp_path / "sealed.hive"
    exe = tmp_path / "standalone"
    common = [*CLI, "build", app, "--target", "hive", *flags]
    jvm = subprocess.run([*common, "--jvm-runtime", "runtime", "-o", hive],
                         cwd=project, env=env, capture_output=True, text=True, timeout=60)
    assert jvm.returncode and "--jvm-runtime cannot be used with --native-provider" in jvm.stderr
    assert not hive.exists()
    subprocess.run([*common, "-o", hive], cwd=project, env=env, check=True, timeout=60)
    subprocess.run([*common, "--self-contained", "-o", exe], cwd=project, env=env, check=True, timeout=60)
    shutil.rmtree(project)
    ordinary = subprocess.check_output([*CLI, "run", hive], cwd=tmp_path, env=env, text=True, timeout=120)
    standalone = subprocess.check_output([exe], cwd=tmp_path, text=True, timeout=60,
                                         env={"PATH": "", "BPACK_CACHE": str(tmp_path / "standalone-cache")})
    assert ordinary == standalone
    assert ordinary.splitlines()[0] == "5.0"
    assert int(ordinary.splitlines()[1]) > 0
