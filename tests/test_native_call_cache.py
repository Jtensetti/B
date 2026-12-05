"""Reusing a direct call site still verifies each new argument."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64"),
                    reason="direct C ABI requires supported Linux")
def test_cached_native_call_site_still_checks_new_arguments(tmp_path):
    arch = platform.machine()
    library = Path("/lib") / f"{arch}-linux-gnu" / "libm.so.6"
    license_path = Path("/usr/share/doc/libc6/copyright")
    if not library.is_file() or not license_path.is_file() or not shutil.which("go") or not shutil.which("cc"):
        pytest.skip("needs Go, C and libm with its license")
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    shutil.copyfile(library, source_dir / "libm.so.6")
    shutil.copyfile(license_path, source_dir / "COPYRIGHT")
    (source_dir / "provider.json").write_text(json.dumps({
        "library": "libm.so.6", "license": "COPYRIGHT",
        "functions": [{"name": "ldexp", "symbol": "ldexp", "type": "f64_f64_i32", "arity": 2}],
    }))
    bee = source_dir / "app.bee"
    bee.write_text(
        "fn scale(n: Int) -> Float = math.ldexp(1.25, n)\n"
        "let first: Int = read_json(next_line())\nprint scale(first)\n"
        "let second: Int = read_json(next_line())\nprint scale(second)\n"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
           "B_CACHE_DIR": str(tmp_path / "compiler-cache")}
    app = tmp_path / "app"
    subprocess.run([sys.executable, "-m", "b_lang.cli", "build", bee, "--target", "hive", "--self-contained",
                    "--native-provider", "math=provider.json", "-o", app],
                   cwd=source_dir, env=env, check=True, timeout=120)
    shutil.rmtree(source_dir)
    clean = {"PATH": "", "BPACK_CACHE": str(tmp_path / "running")}
    good = subprocess.run([app], input=b"3\n2\n", capture_output=True, env=clean, timeout=30)
    assert (good.returncode, good.stdout, good.stderr) == (0, b"10.0\n5.0\n", b""), good
    bad = subprocess.run([app], input=b"3\n2147483648\n", capture_output=True, env=clean, timeout=30)
    assert bad.returncode == 1 and bad.stdout == b"10.0\n", bad
    assert b"argument does not fit i32" in bad.stderr, bad
