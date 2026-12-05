"""CI can distinguish a verified delivery change from an invalid comparison."""
import hashlib
import json
import subprocess
import zlib
from zipfile import ZIP_STORED, ZipFile

from b_lang import native


def test_diff_hive_gate_accepts_reencoding_and_blocks_changed_requirements_or_payload(tmp_path):
    bvm = native.engine()

    def call(*args, expected=0):
        out = subprocess.run([bvm, *map(str, args)], cwd=tmp_path, text=True,
                             capture_output=True, timeout=30)
        assert out.returncode == expected, out
        return out

    source = tmp_path / "report.bee"
    source.write_text("print 42\n", encoding="utf-8")
    initial = tmp_path / "base.hive"
    call("build", source, "--edition", "0.38", "--target", "hive", "-o", initial)
    ir = zlib.decompress(initial.read_bytes()[6:], -15)
    digest = hashlib.sha256(ir).hexdigest()
    leaf = {"path": "program.bir", "size": len(ir), "sha256": digest, "executable": False}
    manifest = {"format": "bpack", "version": 1, "edition": "0.38",
                "targets": [{"os": "any", "arch": "any", "entry": "@bir",
                             "args": ["program.bir"], "files": [leaf]}],
                "external_requirements": []}

    def write(file, payload):
        with ZipFile(file, "w", compression=ZIP_STORED) as archive:
            archive.writestr("bpack.json", json.dumps(manifest))
            archive.writestr("blobs/" + digest, payload)

    replica, declared, invalid = [tmp_path / (name + ".hive") for name in ("replica", "declared", "bad")]
    write(replica, ir)
    assert replica.read_bytes() != initial.read_bytes()
    manifest["external_requirements"] = ["Ledger input"]
    write(declared, ir)
    write(invalid, b"z" + ir[1:])  # Same length, not the declared content.
    changed = tmp_path / "changed.hive"
    source.write_text("print 43\n", encoding="utf-8")
    call("build", source, "--edition", "0.38", "--target", "hive", "-o", changed)
    source.unlink()

    def receipt(file):
        return hashlib.sha256(file.read_bytes()).hexdigest()

    def gate(after, *, expected, digest_override=None):
        return call("diff-hive", "--require-same", "--expect-before-sha256", receipt(initial),
                    "--expect-after-sha256", digest_override or receipt(after), initial, after,
                    expected=expected)

    assert json.loads(gate(replica, expected=0).stdout) == {"targets": []}
    report = gate(declared, expected=3)
    assert not report.stderr
    assert json.loads(report.stdout)["external_requirements"]["after"] == ["Ledger input"]
    assert call("diff-hive", initial, declared).stdout == report.stdout
    targets = json.loads(gate(changed, expected=3).stdout)["targets"]
    assert targets[0]["files"][0]["path"] == "program.bir"
    assert not gate(invalid, expected=1).stdout
    assert "SHA-256 mismatch" in gate(replica, expected=1, digest_override="0" * 64).stderr
    assert "E_USAGE" in call("diff-hive", "--require-same", "--require-same", initial, replica,
                             expected=1).stderr
