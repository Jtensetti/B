"""Preparing a delivery can require the approved receipt and prerequisites."""
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
from zipfile import ZipFile

from b_lang import native


def test_preparing_checked_hive_only_populates_cache_for_the_approved_delivery(tmp_path):
    engine = Path(native.engine()).resolve()
    app_name = "app.exe" if os.name == "nt" else "app"
    app = tmp_path / app_name
    source = tmp_path / "source.bee"
    source.write_text('print "launched"\n', encoding="utf-8")
    subprocess.run([engine, "build", source, "--edition", "0.38", "--target", "native", "-o", app],
                   check=True, timeout=30)
    data = app.read_bytes()
    source.unlink()
    app.unlink()
    digest = sha256(data).hexdigest()
    requirement = "fixture platform ABI"
    arch = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine().lower()]
    manifest = {"format": "bpack", "version": 1, "edition": "0.38", "external_requirements": [requirement],
                "targets": [{"os": platform.system().lower(), "arch": arch,
                             "entry": app_name, "files": [{"path": app_name, "size": len(data),
                                                            "sha256": digest, "executable": True}]}]}
    hive = tmp_path / "approved.hive"
    with ZipFile(hive, "w") as archive:
        archive.writestr("bpack.json", json.dumps(manifest))
        archive.writestr("blobs/" + digest, data)
    receipt = sha256(hive.read_bytes()).hexdigest()
    cache = tmp_path / "cache"
    env = {"PATH": "", "BPACK_CACHE": str(cache)}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]

    for options, diagnostic in (
        (["--expect-sha256", "0" * 64], b"SHA-256 mismatch"),
        (["--expect-sha256", receipt, "--no-declared-externals"], b"fixture platform ABI"),
    ):
        rejected = subprocess.run([engine, "prepare", *options, hive], cwd=tmp_path, env=env,
                                  capture_output=True, timeout=30)
        assert rejected.returncode == 1 and diagnostic in rejected.stderr and not rejected.stdout, rejected
        assert not cache.exists()

    prepared = subprocess.run([engine, "prepare", "--expect-sha256", receipt,
                               "--allow-requirement", requirement, hive], cwd=tmp_path, env=env,
                              capture_output=True, timeout=30)
    assert prepared.returncode == 0 and b"Prepared" in prepared.stdout and b"launched" not in prepared.stdout, prepared
    assert (cache / "targets").is_dir()
    assert subprocess.check_output([engine, "run", hive], cwd=tmp_path, env=env, timeout=30).splitlines() == [b"launched"]
