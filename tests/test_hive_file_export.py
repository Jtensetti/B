"""Recover a single receipt-pinned member with no launch or Hive cache."""
import hashlib
import json
import os
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

from b_lang import native


JAR = "jvm/providers/reporting/logic.jar"
MARKER = b"archived entry must not be executed\n"


def _archive(path, *, damaged=False):
    targets, blobs = [], {}
    for host, arch, payload in (("linux", "amd64", b"v1"), ("windows", "arm64", b"v2"),
                                ("linux", "arm", b"v3"), ("linux", "386", b"v4"),
                                ("linux", "ppc64le", b"v5")):
        files = []
        for member, data, executable in (("app", MARKER, True), (JAR, payload, False)):
            digest = hashlib.sha256(data).hexdigest()
            files.append(dict(path=member, sha256=digest, size=len(data), executable=executable))
            blobs[digest] = b"xx" if damaged and member == JAR else data
        targets.append(dict(os=host, arch=arch, entry="app", files=files))
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("bpack.json", json.dumps(dict(format="bpack", version=1, edition="0.38", targets=targets)))
        for digest, data in blobs.items():
            z.writestr("blobs/" + digest, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_export_hive_file_chooses_exact_target_without_launch(tmp_path):
    bvm = native.engine()
    hive = tmp_path / "report.hive"
    receipt = _archive(hive)
    cache = tmp_path / "never-created"
    env = {**os.environ, "BPACK_CACHE": str(cache)}

    def invoke(archive, digest, member, output, target="linux/amd64"):
        return subprocess.run([bvm, "export-hive-file", "--target", target, "--expect-sha256",
                               digest, archive, member, "-o", output],
                              env=env, capture_output=True, text=True, timeout=30)

    for target, expected in (("linux/amd64", b"v1"), ("windows/arm64", b"v2"),
                             ("linux/arm", b"v3"), ("linux/386", b"v4"), ("linux/ppc64le", b"v5")):
        out = tmp_path / (target.replace("/", "-") + ".jar")
        result = invoke(hive, receipt, JAR, out, target)
        assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
        assert out.read_bytes() == expected
        denied = invoke(hive, receipt, JAR, out)
        assert denied.returncode and "already exists" in denied.stderr
        assert out.read_bytes() == expected

    # A member marked executable in the archive is still recovered as data.
    entry = tmp_path / "app"
    assert invoke(hive, receipt, "app", entry).returncode == 0
    assert entry.read_bytes() == MARKER
    if os.name == "posix":
        assert not entry.stat().st_mode & 0o111

    uncommitted = tmp_path / "not-written"
    for digest, member, target, diagnostic in (
        ("0" * 64, JAR, "linux/amd64", "SHA-256 mismatch"),
        (receipt, JAR, "darwin/arm64", "no exact target"),
        (receipt, "jvm/providers/absent.jar", "linux/amd64", "not declared"),
        (receipt, "../escaped.jar", "linux/amd64", "E_USAGE"),
        (receipt, JAR, "linux/../arm", "E_USAGE"),
        (receipt, JAR, "linux/any", "E_USAGE"),
        (receipt, JAR, "any/arm", "E_USAGE"),
        (receipt, JAR, " linux/arm", "E_USAGE"),
    ):
        rejected = invoke(hive, digest, member, uncommitted, target)
        assert rejected.returncode and diagnostic in rejected.stderr, rejected
        assert not uncommitted.exists()
    rejected = invoke(hive, receipt, JAR, hive)
    assert rejected.returncode and "already exists" in rejected.stderr
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == receipt
    corrupt = tmp_path / "corrupt.hive"
    broken = invoke(corrupt, _archive(corrupt, damaged=True), JAR, uncommitted)
    assert broken.returncode and "checksum mismatch" in broken.stderr, broken
    assert not uncommitted.exists() and not cache.exists()
    assert not list(tmp_path.glob(".bee-export-file-*"))

def test_export_hive_file_can_read_exact_portable_zip_target(tmp_path):
    bvm = native.engine()
    hive, output = tmp_path / "portable.hive", tmp_path / "comb.json"
    payload = b'{"schema":"bir"}'
    fingerprint = hashlib.sha256(payload).hexdigest()
    target = dict(os="any", arch="any", entry="@bir", args=["program.bir"], files=[
        dict(path="program.bir", sha256=fingerprint, size=len(payload), executable=False),
    ])
    with ZipFile(hive, "w") as archive:
        archive.writestr("bpack.json", json.dumps(dict(
            format="bpack", version=1, edition="0.38", targets=[target])))
        archive.writestr("blobs/" + fingerprint, payload)
    digest = hashlib.sha256(hive.read_bytes()).hexdigest()
    result = subprocess.run([bvm, "export-hive-file", "--target", "any/any", "--expect-sha256",
                             digest, hive, "program.bir", "-o", output],
                            capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
    assert output.read_bytes() == payload
