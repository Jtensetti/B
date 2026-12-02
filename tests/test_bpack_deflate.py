"""Existing ZIP readers and the native assembler consume the same indexed blobs."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile

import pytest
from zipfile import ZIP_DEFLATED, ZipFile

from b_lang.bpack import _archive, _platform
from b_lang.native import engine


def test_indexed_deflate_and_corrupt_index_fallback(tmp_path):
    payload = tmp_path / "payload"
    payload.mkdir()
    interesting = (b"A" * (1 << 20) + b"\x00B" * (1 << 19) + bytes(range(251)))
    (payload / "table.dat").write_bytes(interesting)
    binary = "answer.exe" if os.name == "nt" else "answer"
    vm = engine()
    source = Path(__file__).parent / "native_fixtures/early.b"
    subprocess.run([vm, "build", source, "-o", payload / binary], check=True)
    pack = tmp_path / "answer.bpack"
    system, arch = _platform()
    manifest = _archive(payload, pack, "0.37", dict(os=system, arch=arch, entry=binary, args=[]), [])
    key = hashlib.sha256(interesting).hexdigest()
    assert len(manifest["deflate_restarts"][key]) == 2
    with ZipFile(pack) as original:
        # A ZIP client predating this index still reads and verifies the entire file.
        assert original.testzip() is None
        assert original.read("blobs/" + key) == interesting
        broken = tmp_path / "broken-index.bpack"
        with ZipFile(broken, "w", compression=ZIP_DEFLATED) as changed:
            for info in original.infolist():
                if info.filename != "bpack.json":
                    changed.writestr(info, original.read(info))
            manifest["deflate_restarts"][key] = [1, 2]
            changed.writestr("bpack.json", json.dumps(manifest))
    for label, archive in (("normal", pack), ("fallback", broken)):
        cache = tmp_path / label
        result = subprocess.run([vm, archive], text=True, capture_output=True,
                                env={**os.environ, "BPACK_CACHE": str(cache)})
        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines() == ["42"]
        [restored] = (cache / "targets").glob("*/table.dat")
        assert restored.read_bytes() == interesting

@pytest.mark.skipif(not hasattr(zipfile, "ZIP_ZSTANDARD"), reason="requires ZIP method 93 writer")
@pytest.mark.parametrize("storage", ["zstd", "zstd-small-window"])
def test_zstandard_blob_roundtrip_and_combine(tmp_path, storage):
    payload = tmp_path / "payload"
    payload.mkdir()
    data = bytes(range(251)) * 9000
    (payload / "table.dat").write_bytes(data)
    binary = "answer.exe" if os.name == "nt" else "answer"
    vm = engine()
    source = Path(__file__).parent / "native_fixtures/early.b"
    subprocess.run([vm, "build", source, "-o", payload / binary], check=True)
    pack = tmp_path / "source.bpack"
    system, arch = _platform()
    target = dict(os=system, arch=arch, entry=binary, args=[])
    _archive(payload, pack, "0.37", target, [], storage=storage)
    other = tmp_path / "other.bpack"
    _archive(payload, other, "0.37", dict(target, arch="fixture"), [], storage=storage)
    combined = tmp_path / "combined.bpack"
    subprocess.run([vm, "combine", "-o", combined, pack, other], check=True)
    member = "blobs/" + hashlib.sha256(data).hexdigest()
    for archive in (pack, combined):
        with ZipFile(archive) as reader:
            assert reader.testzip() is None
            assert reader.getinfo(member).compress_type == 93
            assert reader.read(member) == data
            if storage == "zstd-small-window":
                # For this multi-MiB blob the streaming frame declares its decoder window.
                import struct
                with archive.open("rb") as stream:
                    stream.seek(reader.getinfo(member).header_offset + 26)
                    name_size, extra_size = struct.unpack("<HH", stream.read(4))
                    stream.seek(name_size + extra_size, 1)
                    assert stream.read(4) == bytes.fromhex("28 b5 2f fd")
                    descriptor, window = stream.read(2)
                assert not descriptor & 0x20
                base = 1 << (10 + (window >> 3))
                assert base + (base >> 3) * (window & 7) <= 512 * 1024
        subprocess.run([vm, "verify", archive], check=True)
        cache = tmp_path / archive.stem
        result = subprocess.run([vm, "run", archive], capture_output=True, text=True, check=True,
                                env={**os.environ, "BPACK_CACHE": str(cache)})
        assert result.stdout.splitlines() == ["42"]
        [restored] = (cache / "targets").glob("*/table.dat")
        assert restored.read_bytes() == data
