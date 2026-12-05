"""Pack an authentic legacy ZIP Hive without changing its embedded program."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import zlib
from zipfile import ZipFile

import pytest

from b_lang import native


FIXTURE = Path(__file__).parent / "native_fixtures/bpack/zip-v1.bpack"


def test_pack_genuine_old_zip_hive_to_source_free_executable(tmp_path):
    engine = Path(native.engine()).resolve()
    source = tmp_path / "old.bpack"
    original = FIXTURE.read_bytes()
    source.write_bytes(original)
    with ZipFile(source) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        sha = manifest["targets"][0]["files"][0]["sha256"]
        comb = archive.read(f"blobs/{sha}")
    binary = tmp_path / ("archived.exe" if os.name == "nt" else "archived")
    subprocess.run([engine, "pack", source, binary], check=True, timeout=30)
    assert source.read_bytes() == original
    data = binary.read_bytes()
    length, content_hash, magic = struct.unpack("<Q32s8s", data[-48:])
    assert magic == b"BIRAPP01" and content_hash == hashlib.sha256(comb).digest()
    assert length == len(comb) and data[-48-length:-48] == comb
    source.unlink()
    env = {"PATH": ""}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    assert subprocess.check_output([binary], cwd=tmp_path, env=env, timeout=30) == b"42\n"


def test_pack_legacy_zip_refuses_dropping_data_and_leaves_existing_output(tmp_path):
    engine = Path(native.engine()).resolve()
    with ZipFile(FIXTURE) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        member = next(name for name in archive.namelist() if name.startswith("blobs/"))
        comb = archive.read(member)
    output = tmp_path / "keep"
    output.write_bytes(b"existing output")
    source = tmp_path / "candidate.hive"
    for variant, diagnostic in (
        ("wrong-target", b"needs a portable Comb target"),
        ("different-edition", b"language edition does not match"),
        ("external", b"Hive declares external requirements"),
        ("other-file", b"cannot discard other payloads"),
        ("different-bytes", b"checksum"),
    ):
        changed = json.loads(json.dumps(manifest))
        spec = changed["targets"][0]
        if variant == "wrong-target":
            spec["arch"] = "amd64"
        elif variant == "different-edition":
            changed["edition"] = "0.38"
        elif variant == "external":
            changed["external_requirements"] = ["rates server"]
        with ZipFile(source, "w") as archive:
            archive.writestr("bpack.json", json.dumps(changed))
            archive.writestr(member, (b" " + comb[1:]) if variant == "different-bytes" else comb)
            if variant == "other-file":
                extra = b"more data"
                archive.writestr("blobs/" + hashlib.sha256(extra).hexdigest(), extra)
        failure = subprocess.run([engine, "pack", source, output], capture_output=True, timeout=30)
        assert failure.returncode and not failure.stdout and diagnostic in failure.stderr, failure.stderr
        assert output.read_bytes() == b"existing output"


@pytest.mark.parametrize("legacy_zip", [False, True])
def test_pack_verified_pure_hive_without_its_sources_or_distribution(tmp_path, legacy_zip):
    engine = Path(native.engine()).resolve()

    def call(*args, expected=0, message=None):
        out = subprocess.run([engine, *args], cwd=tmp_path, capture_output=True, timeout=30)
        assert out.returncode == expected, out
        if message:
            assert message in out.stderr, out
        return out

    hive = tmp_path / "input.hive"
    if legacy_zip:
        hive.write_bytes(FIXTURE.read_bytes())
        with ZipFile(hive) as archive:
            manifest = json.loads(archive.read("bpack.json"))
            sha = manifest["targets"][0]["files"][0]["sha256"]
            raw = archive.read(f"blobs/{sha}")
    else:
        source = tmp_path / "source.bee"
        source.write_text("print 42\n", encoding="utf-8")
        call("build", source, "--edition", "0.38", "--target", "hive", "-o", hive)
        source.unlink()
        raw = zlib.decompress(hive.read_bytes()[6:], -15)
    receipt = hashlib.sha256(hive.read_bytes()).hexdigest()
    output = tmp_path / ("sealed.exe" if os.name == "nt" else "sealed")
    call("pack", "--expect-sha256", "0" * 64, hive, output, expected=1, message=b"SHA-256 mismatch")
    assert not output.exists()
    call("pack", "--expect-sha256", receipt, hive, output)
    data = output.read_bytes()
    length, content_hash, magic = struct.unpack("<Q32s8s", data[-48:])
    assert magic == b"BIRAPP01" and content_hash == hashlib.sha256(raw).digest()
    assert length == len(raw) and data[-48-length:-48] == raw
    call("pack", "--expect-sha256", receipt, hive, output, expected=1, message=b"new path")
    assert output.read_bytes() == data and hashlib.sha256(hive.read_bytes()).hexdigest() == receipt
    hive.unlink()

    env = {"PATH": ""}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    assert subprocess.check_output([output], cwd=tmp_path, env=env, timeout=30) == b"42\n"
