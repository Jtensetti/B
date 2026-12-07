"""Refuse a host below a declared ELF symbol version without starting the app."""
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import zipfile

import pytest

from b_lang import native


def test_inspect_glibc_reads_pinned_engine_and_library_without_launch(tmp_path):
    if (platform.system(), platform.machine()) not in {("Linux", "x86_64"), ("Linux", "aarch64")}:
        pytest.skip("native Hive fixture needs glibc Linux")
    if not shutil.which("cc") or not shutil.which("go"):
        pytest.skip("native Hive fixture needs CC and Go")
    engine = Path(native.engine(cabi=True)).resolve()
    src = tmp_path / "name.c"
    src.write_text('#include <string.h>\nint length(int v) { return v + (int) strlen("Hive"); }\n')
    library = tmp_path / "libname.so"
    subprocess.run(["cc", "-shared", "-fPIC", "-fno-builtin", "-Wl,-soname,libname.so",
                    "-o", library, src], check=True, timeout=30)
    (tmp_path / "LICENSE.txt").write_text("Fixture")
    spec = tmp_path / "provider.json"
    spec.write_text(json.dumps({"library": library.name, "license": "LICENSE.txt",
                                "functions": [{"name": "length", "symbol": "length", "type": "i32", "arity": 1}]}))
    bee = tmp_path / "name.bee"
    bee.write_text("print provider.length(3)\n")
    artifact = tmp_path / "sealed"
    subprocess.run([engine, "build-native-hive", bee, "--provider", "provider=provider.json",
                    "--self-contained", "-o", artifact], cwd=tmp_path, check=True, timeout=30)
    digest = sha256(artifact.read_bytes()).hexdigest()
    lib_digest = sha256(library.read_bytes()).hexdigest()
    bee.unlink()
    library.unlink()
    staging = tmp_path / "staging"
    staging.mkdir()
    cache = tmp_path / "never-created"
    env = {"PATH": "", "HOME": str(tmp_path), "TMPDIR": str(staging), "BPACK_CACHE": str(cache)}
    def inspect(version, expected_digest):
        return subprocess.run([engine, "inspect-glibc", "--host-glibc", version,
                               "--expect-sha256", expected_digest, artifact], cwd=tmp_path, env=env,
                              capture_output=True, timeout=30)
    under = inspect("1.0", digest)
    assert under.returncode == 3 and not under.stderr, under
    report = json.loads(under.stdout)
    assert report["host_below_symbol_floor"] is True
    assert report["objects"][0]["path"] == "@engine"
    assert report["objects"][0]["glibc_symbol_floor"]
    bundled = report["objects"][1]
    assert bundled["path"] == f"native-libraries/{lib_digest}.so"
    assert bundled["glibc_symbol_floor"]
    on_floor = inspect(report["glibc_symbol_floor"], digest)
    assert on_floor.returncode == 0 and not on_floor.stderr, on_floor
    assert json.loads(on_floor.stdout)["host_below_symbol_floor"] is False
    mismatch = inspect("1.0", "0" * 64)
    assert mismatch.returncode == 1 and not mismatch.stdout and b"SHA-256 mismatch" in mismatch.stderr
    outer = tmp_path / "portable.hive"
    subprocess.run([engine, "recover", artifact, "-o", outer, "--executable-snapshot",
                    "--compress", "--expect-sha256", digest], cwd=tmp_path, env=env,
                   check=True, timeout=30)
    archive_bytes = outer.read_bytes()
    receipt = sha256(archive_bytes).hexdigest()
    with zipfile.ZipFile(outer) as contents:
        assert any(row.compress_type == zipfile.ZIP_DEFLATED for row in contents.infolist()
                   if row.filename.startswith("blobs/"))
    artifact.unlink()
    arch = "amd64" if platform.machine() == "x86_64" else "arm64"
    missing = "arm64" if arch == "amd64" else "amd64"

    def inspect_archive(target, expected_digest=receipt):
        return subprocess.run([engine, "inspect-glibc", "--embedded-native", "--target", target,
                               "--host-glibc", "1.0", "--expect-sha256", expected_digest, outer],
                              cwd=tmp_path, env=env, capture_output=True, timeout=30)

    nested = inspect_archive(f"linux/{arch}")
    assert (nested.returncode, nested.stdout, nested.stderr) == (3, under.stdout, b""), nested
    for target, expected_digest, error in ((f"linux/{missing}", receipt, b"no exact target"),
                                ("windows/amd64", receipt, b"E_USAGE"),
                                (f"linux/{arch}", "0" * 64, b"SHA-256 mismatch")):
        denied = inspect_archive(target, expected_digest)
        assert denied.returncode == 1 and not denied.stdout and error in denied.stderr, denied
    assert outer.read_bytes() == archive_bytes
    assert not cache.exists() and not list(staging.iterdir())
