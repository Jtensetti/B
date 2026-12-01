"""Existing ZIP readers and the native assembler consume the same indexed blobs."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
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
