"""One command runs exactly the Hive bytes approved by an operator."""
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
from zipfile import ZipFile

import pytest

from b_lang import native


@pytest.mark.parametrize("target", ["compact", "hosted"])
def test_verify_and_run_approved_hive_only(tmp_path, target):
    engine = Path(native.engine()).resolve()
    app_name = "app.exe" if os.name == "nt" else "app"
    source = tmp_path / "source.bee"
    hive = tmp_path / "approved.hive"
    staging = tmp_path / "staging"
    staging.mkdir()
    target_platform = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
    arch = target_platform[platform.machine().lower()]

    def build(message, output):
        source.write_text(f'print "{message}"\n', encoding="utf-8")
        if target == "compact":
            subprocess.run([engine, "build", source, "--edition", "0.38", "--target", "hive", "-o", output],
                           check=True, timeout=30)
        else:
            app = tmp_path / app_name
            subprocess.run([engine, "build", source, "--edition", "0.38", "--target", "native", "-o", app],
                           check=True, timeout=30)
            data = app.read_bytes()
            digest = sha256(data).hexdigest()
            manifest = {
                "format": "bpack", "version": 1, "edition": "0.38", "external_requirements": [],
                "targets": [{"os": platform.system().lower(), "arch": arch, "entry": app_name,
                             "files": [{"path": app_name, "size": len(data),
                                        "sha256": digest, "executable": True}]}],
            }
            with ZipFile(output, "w") as archive:
                archive.writestr("bpack.json", json.dumps(manifest))
                archive.writestr("blobs/" + digest, data)
            app.unlink()
        source.unlink()

    build("approved", hive)
    original = hive.read_bytes()
    receipt = sha256(original).hexdigest()
    cache = tmp_path / "cache"
    env = {"PATH": "", "BPACK_CACHE": str(cache), "TMPDIR": str(staging),
           "TEMP": str(staging), "TMP": str(staging)}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]

    def call(*args):
        return subprocess.run([engine, "run", *args], cwd=tmp_path, env=env, capture_output=True, timeout=30)

    wrong = call("--expect-sha256", "0" * 64, hive)
    assert wrong.returncode == 1 and not wrong.stdout and b"SHA-256 mismatch" in wrong.stderr
    assert not cache.exists() and not list(staging.iterdir())
    invalid = call("--expect-sha256", "broken", hive)
    assert invalid.returncode == 1 and b"E_USAGE" in invalid.stderr
    approved = call("--expect-sha256", receipt.upper(), hive)
    assert (approved.returncode, approved.stdout.splitlines(), approved.stderr) == (0, [b"approved"], b"")
    assert hive.read_bytes() == original and not list(staging.iterdir())
    assert not (cache / "launch").exists()
    assert call(hive).stdout.splitlines() == [b"approved"]

    alternate = tmp_path / "new.hive"
    build("different", alternate)
    alternate.replace(hive)
    assert call(hive).stdout.splitlines() == [b"different"]
    rejected = call("--expect-sha256", receipt, hive)
    assert rejected.returncode == 1 and not rejected.stdout and b"SHA-256 mismatch" in rejected.stderr
    assert not list(staging.iterdir())
