"""Refuse a host below a declared ELF symbol version without starting the app."""
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import zipfile

import pytest

from b_lang import native


def _assert_requested_loader(report, engine):
    if readelf := shutil.which("readelf"):
        headers = subprocess.check_output([readelf, "-lW", engine], text=True, timeout=30)
        interpreter = re.search(r"Requesting program interpreter: ([^\]]+)", headers)
        assert report.get("elf_interpreter") == (interpreter.group(1) if interpreter else None)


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
    _assert_requested_loader(report, engine)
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


def test_inspect_glibc_reads_pure_executable_inside_hive(tmp_path):
    if (platform.system(), platform.machine()) not in {("Linux", "x86_64"), ("Linux", "aarch64")}:
        pytest.skip("ELF preflight requires supported Linux")
    engine = Path(native.engine()).resolve()
    src = tmp_path / "quiet.bee"
    src.write_text('print "never execute during inspection"\n')
    app = tmp_path / "quiet"
    archive = tmp_path / "quiet.hive"
    staging = tmp_path / "staging"
    staging.mkdir()
    cache = tmp_path / "no-cache"
    env = {"PATH": "", "HOME": str(tmp_path), "TMPDIR": str(staging), "BPACK_CACHE": str(cache)}

    def run(*args, check=False):
        return subprocess.run([engine, *args], env=env, cwd=tmp_path, check=check,
                              capture_output=True, timeout=30)

    run("build", src, "--edition", "0.39-preview", "--target", "native", "-o", app, check=True)
    src.unlink()
    executable_receipt = sha256(app.read_bytes()).hexdigest()
    run("recover", app, "-o", archive, "--executable-snapshot", "--compress",
        "--expect-sha256", executable_receipt, check=True)
    receipt = sha256(archive.read_bytes()).hexdigest()
    direct = run("inspect-glibc", "--host-glibc", "1.0", "--expect-sha256", executable_receipt, app)
    app.unlink()
    target = "linux/amd64" if platform.machine() == "x86_64" else "linux/arm64"
    prefix = ("inspect-glibc", "--embedded-native", "--target", target, "--host-glibc", "1.0", "--expect-sha256")
    nested = run(*prefix, receipt, archive)
    assert (nested.returncode, nested.stdout, nested.stderr) == (direct.returncode, direct.stdout, b""), nested
    report = json.loads(nested.stdout)
    assert report["target"] == target
    _assert_requested_loader(report, engine)
    assert report["objects"] == [{"path": "@engine", "glibc_symbol_floor": report["glibc_symbol_floor"]}]
    if report["glibc_symbol_floor"] is None:
        assert nested.returncode == 0 and "host_below_symbol_floor" not in report
    else:
        assert nested.returncode == 3 and report["host_below_symbol_floor"] is True
    deny = run(*prefix, "0" * 64, archive)
    assert deny.returncode == 1 and not deny.stdout and b"SHA-256 mismatch" in deny.stderr
    if target == "linux/amd64":
        probe = ("inspect-glibc", "--embedded-native", "--target", target, "--host-x86-level")
        supported = run(*probe, "v4", "--expect-sha256", receipt, archive)
        assert not supported.returncode and not supported.stderr, supported
        level = json.loads(supported.stdout)
        assert level["engine_goamd64_floor"] in {"v1", "v2", "v3", "v4"}
        assert level["host_x86_level"] == "v4"
        assert level["host_below_engine_goamd64_floor"] is False
        rejected = run(*probe, "v0", "--expect-sha256", receipt, archive)
        assert rejected.returncode == 1 and not rejected.stdout
    else:
        rejected = run("inspect-glibc", "--embedded-native", "--target", target,
                       "--host-x86-level", "v1", "--expect-sha256", receipt, archive)
        assert rejected.returncode == 1 and not rejected.stdout
    assert not list(staging.iterdir()) and not cache.exists()
