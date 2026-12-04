import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from b_lang import jvm, native
from b_lang.types import BError


ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "b_lang.cli"]
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}
MANIFEST = """jars = ["second.jar", "first.jar"]
[functions.twice]
class = "sample.Entry"
method = "twice"
args = ["int"]
returns = "int"
[functions.empty]
class = "sample.Entry"
method = "empty"
args = []
returns = "boolean"
"""
CLIENT = 'use py:sample_lib as j\nprint j.twice(21)\nprint j.empty()\n'


def test_explicit_jar_dependencies_and_annotation(tmp_path):
    with ZipFile(tmp_path / "first.jar", "w") as jar:
        jar.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\nClass-Path: missing.jar\n")
    with ZipFile(tmp_path / "second.jar", "w"):
        pass
    manifest = tmp_path / "provider.toml"
    manifest.write_text(MANIFEST)
    provider = tmp_path / "sample_lib"
    with pytest.raises(BError, match="Declare JAR dependencies explicitly"):
        jvm.generate(manifest, provider)
    assert not provider.exists()
    with ZipFile(tmp_path / "first.jar", "w"):
        pass
    jvm.generate(manifest, provider)
    assert "def twice(a0: int) -> int" in (provider / "__init__.py").read_text()
    source = tmp_path / "client.bee"
    source.write_text(CLIENT.replace("21", '"21"'))
    result = subprocess.run([*CLI, "check", "--strict", "--edition", "0.38", source],
                            cwd=tmp_path, env=ENV, capture_output=True, text=True)
    assert result.returncode and "E_TYPE" in result.stderr


def test_seal_jvm_with_its_runtime_and_transitive_jar(tmp_path):
    pytest.importorskip("jpype")
    pytest.importorskip("PyInstaller")
    if not sys.platform.startswith("linux") or not shutil.which("javac"):
        pytest.skip("fixture requires a Linux JDK")
    project = tmp_path / "project"
    project.mkdir()
    folder = project / "sample"
    folder.mkdir()
    (folder / "Dep.java").write_text(
        "package sample; public class Dep { static int twice(int x) {return 2 * x;} }")
    (folder / "Entry.java").write_text(
        "package sample; public class Entry { public static int twice(int x) {return Dep.twice(x);} "
        "public static boolean empty() {return false;} }")
    subprocess.run(["javac", "sample/Dep.java", "sample/Entry.java"], cwd=project, check=True)
    for jar, name in (("first.jar", "Dep"), ("second.jar", "Entry")):
        path = f"sample/{name}.class"
        with ZipFile(project / jar, "w") as archive:
            archive.write(project / path, path)
    manifest = project / "provider.toml"
    manifest.write_text(MANIFEST)
    subprocess.run([*CLI, "bind-jvm", manifest, "-o", "sample_lib"], cwd=project, env=ENV, check=True)
    (project / "client.bee").write_text(CLIENT)
    common = ["--strict", "--edition", "0.38", "client.bee"]
    run = subprocess.check_output([*CLI, "run", *common], cwd=project, env=ENV, text=True)
    assert run == "42\nFalse\n"
    # The Bee client mentions only a Python wrapper, not the Java provider.
    (project / "bridge.py").write_text(
        "from sample_lib import empty as _empty, twice as _twice\n"
        "def empty() -> bool: return _empty()\n"
        "def twice(x: int) -> int: return _twice(x)\n")
    (project / "client.bee").write_text(CLIENT.replace("py:sample_lib", "py:bridge"))
    command = [*CLI, "build", "--target", "hive", *common, "-o", str(tmp_path / "app.hive")]
    missing = subprocess.run(command, cwd=project, env=ENV, capture_output=True, text=True)
    assert missing.returncode and "Pass --jvm-runtime" in missing.stderr
    home = Path(shutil.which("javac")).resolve().parent.parent
    runtime = project / "runtime"
    # A JDK installation may symlink into host package-manager directories.
    # This fixture supplies a complete standalone JRE tree explicitly.
    shutil.copytree(home, runtime, ignore=shutil.ignore_patterns("src.zip"), ignore_dangling_symlinks=True)
    subprocess.run([*command, "--jvm-runtime", str(runtime)], cwd=project, env=ENV, check=True)
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    result = subprocess.check_output([str(engine), "run", str(tmp_path / "app.hive")], cwd=tmp_path,
                                     env={"PATH": "", "BPACK_CACHE": str(tmp_path / "cache"),
                                          "JAVA_HOME": str(tmp_path / "absent")}, text=True)
    assert result == run
