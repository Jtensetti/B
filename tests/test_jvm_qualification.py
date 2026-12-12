"""An actual JVM started by a contract worker must not block CLI exit."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def java_provider(tmp_path):
    pytest.importorskip("jpype")
    javac = shutil.which("javac")
    if not javac:
        pytest.skip("fixture requires a JDK")
    src = tmp_path / "Logic.java"
    artifacts = tmp_path / "classes"
    artifacts.mkdir()
    manifest = tmp_path / "provider.toml"
    manifest.write_text(
        'jars = ["logic.jar"]\n[functions.truth]\n'
        'class = "sample.Logic"\nmethod = "truth"\n'
        'args = ["boolean"]\nreturns = "boolean"\n',
        encoding="utf-8",
    )
    client = tmp_path / "client.bee"
    client.write_text("use py:sample_lib as j\nprint j.truth(true)\n", encoding="utf-8")
    inputs = tmp_path / "inputs.json"
    inputs.write_text('{"py:sample_lib.truth":[[true],[false]]}', encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    provider = tmp_path / "sample_lib"

    def cli(*args):
        return subprocess.run(
            [sys.executable, "-m", "b_lang.cli", *args],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
        )

    def bind(result, guard=""):
        src.write_text(
            "package sample; public class Logic { "
            f"public static boolean truth(boolean value) {{ {guard} return {result}; }} }}",
            encoding="utf-8",
        )
        subprocess.run([javac, "-d", artifacts, src], check=True, timeout=30)
        with ZipFile(tmp_path / "logic.jar", "w") as jar:
            jar.write(artifacts / "sample" / "Logic.class", "sample/Logic.class")
        if provider.exists():
            shutil.rmtree(provider)
        bound = cli("bind-jvm", "--verify", manifest, "-o", provider)
        assert bound.returncode == 0, bound

    return bind, cli, client, inputs


def test_qualification_replays_pinned_java_and_exits(java_provider):
    bind, cli, client, inputs = java_provider
    bind("value")
    recorded = cli("qualify", client, "--edition", "0.38", "--cases", inputs)
    assert recorded.returncode == 0, recorded
    lock = client.with_suffix(".bee.api-lock.json")
    data = json.loads(lock.read_bytes())
    original = lock.read_bytes()
    calls = data["operations"]["py:sample_lib.truth"]["calls"]
    assert {tuple(row["args"]): row["output"] for row in calls} == {(True,): True, (False,): False}
    accepted = cli("verify-api", client, "--edition", "0.38")
    assert accepted.returncode == 0, accepted
    bind("!value")
    rejected = cli("verify-api", client, "--edition", "0.38")
    assert rejected.returncode == 1 and "E_API_BEHAVIOR" in rejected.stderr, rejected
    assert lock.read_bytes() == original


def test_changed_java_exception_blocks_verification_and_publication(java_provider, tmp_path):
    bind, cli, client, inputs = java_provider
    flags = (client, "--edition", "0.39-preview")
    bind("value", 'if (!value) throw new IllegalArgumentException("bad value");')
    recorded = cli("qualify", *flags, "--cases", inputs)
    assert recorded.returncode == 0, recorded
    lock = client.with_suffix(".bee.api-lock.json")
    original = lock.read_bytes()

    # Changing a message alone is permitted by the kind-based contract.
    bind("value", 'if (!value) throw new IllegalArgumentException("reworded");')
    accepted = cli("verify-api", *flags)
    assert accepted.returncode == 0, accepted

    bind("value", 'if (!value) throw new IllegalStateException("bad value");')
    approved = tmp_path / "approved.hive"
    approved.write_bytes(b"previous delivery")
    for result in (cli("verify-api", *flags), cli("build", *flags, "--target", "hive", "-o", approved)):
        assert result.returncode == 1 and "E_API_BEHAVIOR" in result.stderr, result
        assert "java.lang.IllegalArgumentException" in result.stderr
        assert "java.lang.IllegalStateException" in result.stderr
    assert lock.read_bytes() == original
    assert approved.read_bytes() == b"previous delivery"
