"""Fresh Preview native providers keep Float returns finite."""
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

import pytest

from b_lang import native

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "b_lang.cli"]


def test_native_preview_rejects_nonfinite_libm_results_before_output(tmp_path):
    system, arch = platform.system(), platform.machine()
    if system != "Linux" or arch not in {"x86_64", "aarch64"}:
        pytest.skip("direct native provider fixture uses Linux glibc")
    lib = Path(f"/lib/{arch}-linux-gnu/libm.so.6")
    if not lib.is_file():
        pytest.skip("direct native provider fixture needs glibc libm")
    if not shutil.which("cc") or not shutil.which("go"):
        pytest.skip("direct native fixture needs C and Go to build")
    shutil.copyfile(lib, tmp_path / "libm.so.6")
    (tmp_path / "LICENSE.txt").write_text("Local GNU libm test fixture", encoding="utf-8")
    config = {"library": "libm.so.6", "license": "LICENSE.txt", "functions": [
        {"name": "root", "symbol": "sqrt", "type": "f64", "arity": 1},
        {"name": "power", "symbol": "pow", "type": "f64", "arity": 2},
        {"name": "scale", "symbol": "ldexp", "type": "f64_f64_i32", "arity": 2},
        {"name": "yn", "symbol": "yn", "type": "f64_i32_f64", "arity": 2},
    ]}
    (tmp_path / "libm.json").write_text(json.dumps(config), encoding="utf-8")
    source = tmp_path / "math.bee"
    flags = ["--native-provider", "m=libm.json", "--target", "hive"]
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}

    def run(*args, environment=env):
        return subprocess.run(list(map(str, args)), env=environment, cwd=tmp_path,
                              capture_output=True, timeout=120)

    engine = native.engine(cabi=True)
    env_offline = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "new-cache")}
    source.write_text("print m.root(-1.0)\n", encoding="utf-8")
    legacy = tmp_path / "frozen.hive"
    result = run(*CLI, "build", source, "--edition", "0.38", *flags, "-o", legacy)
    assert result.returncode == 0, result
    good = tmp_path / "finite.hive"
    source.write_text("print m.root(4.0)\nprint m.root(-0.0)\nprint m.scale(0.5, 2)\n", encoding="utf-8")
    result = run(*CLI, "build", source, "--edition", "0.39-preview", *flags, "-o", good)
    assert result.returncode == 0, result
    original = good.read_bytes()
    examples = tmp_path / "finite-examples.bee"
    examples.write_text("example m.root(-1.0) == 0.0\n", encoding="utf-8")
    denied = run(*CLI, "build", source, "--edition", "0.39-preview", *flags,
                 "--native-examples", examples, "-o", good)
    assert denied.returncode and b"returned a non-finite Float" in denied.stderr, denied
    assert good.read_bytes() == original
    cases = ["m.root(-1.0)", "m.power(-1.0, 0.5)", "m.scale(1.0, 1024)", "m.yn(1, 0.0)"]
    for index, call in enumerate(cases):
        source.write_text(f"print {call}\n", encoding="utf-8")
        target = tmp_path / f"bad-{index}"
        result = run(*CLI, "build", source, "--edition", "0.39-preview", *flags, "--self-contained", "-o", target)
        assert result.returncode == 0, result
    for filename in (source, examples, tmp_path / "libm.so.6", tmp_path / "libm.json", tmp_path / "LICENSE.txt"):
        filename.unlink()
    old = run(engine, "run", legacy, environment=env_offline)
    assert (old.returncode, old.stdout, old.stderr) == (0, b"nan\n", b""), old
    replay = run(engine, "run", good, environment=env_offline)
    assert replay.returncode == 0 and not replay.stderr, replay
    numbers = [float(line) for line in replay.stdout.splitlines()]
    assert numbers == [2.0, -0.0, 2.0] and math.copysign(1, numbers[1]) == -1, replay
    for index in range(len(cases)):
        replay = run(tmp_path / f"bad-{index}", environment=env_offline)
        assert replay.returncode and not replay.stdout and b"returned a non-finite Float" in replay.stderr, replay
