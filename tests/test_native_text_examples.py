"""Seal and replay a real Text-taking native function through the Bee CLI."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import zlib

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_zlib_text_examples_survive_offline_library_replacement(tmp_path):
    arch = platform.machine()
    if platform.system() != "Linux" or arch not in ("x86_64", "aarch64"):
        pytest.skip("native Hive needs supported Linux")
    library = Path(f"/lib/{arch}-linux-gnu/libz.so.1")
    license_file = Path("/usr/share/doc/zlib1g/copyright")
    if not (library.is_file() and license_file.is_file() and shutil.which("cc") and shutil.which("go")):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("fixture needs zlib, its license, Go, and a C compiler")
        pytest.skip("missing native toolchain or zlib")
    project = tmp_path / "source"
    project.mkdir()
    shutil.copyfile(library, project / "libchecksum.so")
    shutil.copyfile(license_file, project / "LICENSE")
    (project / "provider.json").write_text(json.dumps({
        "library": "libchecksum.so", "license": "LICENSE",
        "functions": [{"name": "checksum", "symbol": "crc32_z", "type": "u64_text", "arity": 2}],
    }), encoding="utf-8")
    inputs = ["Bee 🍯", "", 'Be\0"e']
    calls = [f"compression.checksum(33, {json.dumps(value, ensure_ascii=False)})" for value in inputs]
    expected = [zlib.crc32(value.encode("utf-8"), 33) for value in inputs]
    (project / "app.bee").write_text("".join(f"print {call}\n" for call in calls), encoding="utf-8")
    (project / "examples.bee").write_text(
        "".join(f"example {call} == {answer}\n" for call, answer in zip(calls, expected)), encoding="utf-8"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    env.pop("BVM", None)

    def cli(action, *args):
        return subprocess.run(
            [sys.executable, "-m", "b_lang.cli", action, "app.bee", "--native-provider",
             "compression=provider.json", *args],
            cwd=project, env=env, text=True, capture_output=True, timeout=120,
        )

    # Only literal inputs are allowed, even when an expression would produce Text.
    (project / "invalid.bee").write_text(
        'example compression.checksum(33, "Bee" + " 🍯") == 0\n', encoding="utf-8"
    )
    assert cli("check", "--native-examples", "invalid.bee").returncode == 1
    old, new = tmp_path / "previous", tmp_path / "replacement"
    flags = ("--target", "hive", "--self-contained")
    sealed = cli("build", *flags, "--native-examples", "examples.bee", "-o", str(old))
    assert sealed.returncode == 0, sealed.stderr
    old_bytes = old.read_bytes()

    # Supply the same ABI with observably wrong behavior. Only the archived
    # examples should decide whether the new library is accepted.
    (project / "examples.bee").unlink()
    (project / "bad.c").write_text(
        "#include <stddef.h>\nunsigned long crc32_z(unsigned long seed, "
        "const unsigned char *data, size_t size) { return 0; }\n",
        encoding="utf-8",
    )
    subprocess.run(["cc", "-shared", "-fPIC", "-o", "libchecksum.so", "bad.c"],
                   cwd=project, check=True, timeout=30)
    rejected = cli("build", *flags, "--native-baseline", str(old), "-o", str(new))
    assert rejected.returncode == 1 and "E_LIBRARY_BEHAVIOR" in rejected.stderr, rejected.stderr
    assert not new.exists() and old.read_bytes() == old_bytes

    shutil.rmtree(project)
    restored = subprocess.run(
        [old], cwd=tmp_path, env={"PATH": "", "BPACK_CACHE": str(tmp_path / "run-cache")},
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert restored.stdout.splitlines() == list(map(str, expected))
