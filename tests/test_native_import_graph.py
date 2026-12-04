"""A native provider called through two levels of Bee source modules."""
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


def test_native_provider_through_nested_modules(tmp_path):
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64"):
        pytest.skip("native imports need supported Linux")
    if not shutil.which("go") or not shutil.which("cc"):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("the normal Bee build needs Go and a C compiler")
        pytest.skip("the normal Bee build needs Go and a C compiler")

    project = tmp_path / "source"
    project.mkdir()
    contents = {
        "app.bee": (
            'import "./helper.bee" as helper\nimport "./other.bee" as other\n'
            'print helper.result() + other.result()\nprint helper.tax(100.0)\n'
        ),
        "helper.bee": (
            'import "./leaf.bee" as leaf\n'
            'fn price(t: leaf.Tier) -> Int pure = match t {\n'
            '  leaf.Tier.Free => 0,\n  leaf.Tier.Pro(seats) => seats * 25\n}\n'
            'record Box { value: Int }\n'
            'fn shadow() -> Int = [leaf.value for leaf in [Box(5)]][0] ?? -100\n'
            'fn result() -> Int = leaf.value() + price(leaf.Tier.Free) + shadow()\n'
            'fn tax(amount: Float) -> Float = leaf.tax(amount)\n'
        ),
        "leaf.bee": (
            'enum Tier { Free, Pro(Int) }\nfn value() -> Int = 1\n'
            'fn tax(amount: Float) -> Float = tariff.vat(amount)\n'
        ),
        "other.bee": 'import "./second_leaf.bee" as leaf\nfn result() -> Int = leaf.value()\n',
        "second_leaf.bee": "fn value() -> Int = 2\n",
        "expected.bee": "example tariff.vat(100.0) == 25.0\n",
        "tariff.c": "double vat(double x) { return x * .25; }\n",
        "LICENSE": "Local test fixture.\n",
        "provider.json": json.dumps({
            "library": "libtariff.so", "license": "LICENSE",
            "functions": [{"name": "vat", "symbol": "vat", "type": "f64", "arity": 1}],
        }),
    }
    for name, value in contents.items():
        (project / name).write_text(value)
    subprocess.run(["cc", "-shared", "-fPIC", "-o", "libtariff.so", "tariff.c"],
                   cwd=project, check=True, timeout=30)
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    env.pop("BVM", None)
    provider = ["app.bee", "--native-provider", "tariff=provider.json"]

    def bee(action, *args, check=True):
        return subprocess.run([*CLI, action, *provider, *args], cwd=project, env=env,
                              capture_output=True, text=True, timeout=120, check=check)

    bee("check")
    build = ["--target", "hive", "--self-contained"]
    old = tmp_path / "old-app"
    new = tmp_path / "new-app"
    bee("build", *build, "--native-examples", "expected.bee", "-o", old)
    original = old.read_bytes()
    (project / "leaf.bee").write_text(contents["leaf.bee"].replace(" = 1", " = 999"))
    failed = bee("build", *build, "--native-baseline", old, "-o", new, check=False)
    assert failed.returncode and "source differs" in failed.stderr, failed.stderr
    assert old.read_bytes() == original and not new.exists()
    shutil.rmtree(project)
    replay_env = {"PATH": "", "BPACK_CACHE": str(tmp_path / "run-cache")}
    assert subprocess.check_output([old], cwd=tmp_path, env=replay_env, text=True, timeout=30) == "8\n25.0\n"
