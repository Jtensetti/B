import hashlib
import json
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from b_lang import bpack, native
from b_lang.types import BError


def test_sealed_link_keeps_checked_provider_after_deletion(tmp_path):
    client = tmp_path / "client.bee"
    lib = tmp_path / "provider.bee"
    compiled = tmp_path / "provider.bir"
    client.write_text("fn price(n: Int) -> Int = n\nprint price(7)\n")
    lib.write_text("fn charge(n: Int) -> Int pure = n * 2\n")
    vm = native.engine()
    subprocess.run([vm, "build", lib, "--target", "bir", "-o", compiled], check=True)
    (tmp_path / "b.toml").write_text('[language]\nedition="0.1"\n[libraries]\nrates="provider.bir"\n'
                                     '[bindings]\nprice="rates.charge"\n[compatibility]\nexamples="cases.json"\n')
    cases = tmp_path / "cases.json"
    cases.write_text('{"rates.charge":[{"args":[7],"output":14}]}')
    pack = tmp_path / "demo.bpack"
    bpack.build(client, pack)
    archived = pack.read_bytes()
    bpack.build(client, pack)
    assert pack.read_bytes() == archived
    cases.write_text('{"rates.charge":[{"args":[7],"output":15}]}')
    with pytest.raises(BError):
        bpack.build(client, pack)
    assert pack.read_bytes() == archived
    for source in [client, lib, compiled, cases, tmp_path / "b.toml"]:
        source.unlink()
    assert subprocess.check_output([vm, "run", pack], text=True) == "14\n"


def test_archive_accepts_relative_staging_root_without_changing_member_names(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stage = Path("stage")
    stage.mkdir()
    (stage / "sample").write_bytes(b"sample contents")
    output = tmp_path / "relative.bpack"
    target = {"os": "any", "arch": "any", "entry": "@bir", "args": ["sample"]}
    manifest = bpack._archive(stage, output, "0.37", target, [])
    assert [row["path"] for row in manifest["targets"][0]["files"]] == ["sample"]
    with ZipFile(output) as archive:
        assert archive.read("blobs/" + hashlib.sha256(b"sample contents").hexdigest()) == b"sample contents"


def test_identical_payloads_share_one_zip_member(tmp_path):
    stage = tmp_path / "staging"
    stage.mkdir()
    contents = b"archived library data" * 1024
    (stage / "a").write_bytes(contents)
    (stage / "b").write_bytes(contents)
    out = tmp_path / "files.bpack"
    target = {"os": "any", "arch": "any", "entry": "@bir", "args": ["a"]}
    bpack._archive(stage, out, "0.37", target, [])
    with ZipFile(out) as archive:
        digest = hashlib.sha256(contents).hexdigest()
        assert sorted(archive.namelist()) == ["blobs/" + digest, "bpack.json"]
        assert archive.read("blobs/" + digest) == contents
        files = json.loads(archive.read("bpack.json"))["targets"][0]["files"]
        assert [(f["path"], f["sha256"]) for f in files] == [("a", digest), ("b", digest)]


def test_mixed_hosted_link_checks_contract_and_embeds_provider(tmp_path, monkeypatch):
    pytest.importorskip("PyInstaller")
    vm = native.engine()
    client = tmp_path / "client.bee"
    lib = tmp_path / "provider.bee"
    compiled = tmp_path / "provider.bir"
    client.write_text("use py:math as m\nfn price(n: Int) -> Int = n\nprint price(7)\nprint m.sqrt(81.0)\n")
    lib.write_text("fn charge(n: Int) -> Int pure = n * 2\n")
    subprocess.run([vm, "build", lib, "--target", "bir", "-o", compiled], check=True)
    (tmp_path / "b.toml").write_text('[language]\nedition="0.37"\n[libraries]\nrates="provider.bir"\n'
                                     '[bindings]\nprice="rates.charge"\n[compatibility]\nexamples="cases.json"\n')
    cases = tmp_path / "cases.json"
    cases.write_text('{"rates.charge":[{"args":[7],"output":14}]}')
    pack = tmp_path / "demo.bpack"
    bpack.build(client, pack)
    with pack.open("rb") as package:
        archived_sha = hashlib.file_digest(package, "sha256").digest()
    cases.write_text('{"rates.charge":[{"args":[7],"output":21}]}')
    with pytest.raises(BError):
        bpack.build(client, pack)
    with pack.open("rb") as package:
        assert hashlib.file_digest(package, "sha256").digest() == archived_sha
    for source in [client, lib, compiled, cases, tmp_path / "b.toml"]:
        source.unlink()
    monkeypatch.setenv("BPACK_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("PATH", str(tmp_path / "without-hosts"))
    assert subprocess.check_output([vm, "run", pack], text=True) == "14\n9.0\n"


def test_fast_start_stores_large_host_images_and_preserves_every_byte(tmp_path):
    import io
    from zipfile import ZIP_DEFLATED, ZIP_STORED

    stage = tmp_path / "stage"
    stage.mkdir()
    # ELF64 header distinguishes a loadable shared object from a relocatable object.
    image = bytearray(1 << 20)
    image[:6] = b"\x7fELF\x02\x01"
    image[16] = 3
    (stage / "host").write_bytes(image)
    (stage / "small-image").write_bytes(image[:100])
    image[16] = 1
    (stage / "linked-at-build.o").write_bytes(image)
    # Check Windows DLL and Mach-O shared library recognition on every test OS.
    pe = bytearray(1 << 20)
    pe[:2] = b"MZ"
    pe[60:64] = (96).to_bytes(4, "little")
    pe[96:100] = b"PE\0\0"
    pe[118] = 2
    macho = bytearray(1 << 20)
    macho[:4] = bytes.fromhex("cffaedfe")
    macho[12] = 6
    for data in (pe, macho):
        stream = io.BytesIO(data)
        assert bpack._native_image(stream, len(data))
        assert stream.tell() == 0
    pack = tmp_path / "fast.bpack"
    target = {"os": "linux", "arch": "amd64", "entry": "host", "args": []}
    bpack._archive(stage, pack, "0.37", target, [], "fast-start")
    with ZipFile(pack) as z:
        records = json.loads(z.read("bpack.json"))["targets"][0]["files"]
        for rec in records:
            name = "blobs/" + rec["sha256"]
            assert z.read(name) == (stage / rec["path"]).read_bytes()
            assert z.getinfo(name).compress_type == (ZIP_STORED if rec["path"] == "host" else ZIP_DEFLATED)


def test_fast_start_preserves_medium_images_and_keeps_data_compressed(tmp_path):
    from zipfile import ZIP_DEFLATED, ZIP_STORED

    stage = tmp_path / "extensions"
    stage.mkdir()
    image = bytearray(128 << 10)
    image[:6] = b"\x7fELF\x02\x01"
    image[16] = 3
    (stage / "module").write_bytes(image)
    (stage / "short").write_bytes(image[:-1])
    image[16] = 1
    (stage / "object").write_bytes(image)
    target = {"os": "linux", "arch": "amd64", "entry": "module", "args": []}
    manifests = []
    for profile in ("compact", "fast-start"):
        archive = tmp_path / (profile + ".hive")
        manifest = bpack._archive(stage, archive, "0.39-preview", target, [], profile)
        manifests.append(manifest)
        with ZipFile(archive) as z:
            for item in manifest["targets"][0]["files"]:
                blob = "blobs/" + item["sha256"]
                assert z.read(blob) == (stage / item["path"]).read_bytes()
                unpacked = item["path"] == "module" and profile == "fast-start"
                assert z.getinfo(blob).compress_type == (ZIP_STORED if unpacked else ZIP_DEFLATED)
    assert manifests[0] == manifests[1]


def test_fast_start_bounds_uncompressed_companions_even_with_host_aliases(tmp_path):
    from zipfile import ZIP_DEFLATED, ZIP_STORED

    stage = tmp_path / "runtime"
    stage.mkdir()
    host = bytearray(200_000)
    host[:6] = b"\x7fELF\x02\x01"
    host[16] = 3
    for name in ("app", "alias"):
        (stage / name).write_bytes(host)
    target = {"os": "linux", "arch": "amd64", "entry": "app", "args": []}
    for size in (10_000, 10_001):
        data = b"z" * size
        (stage / "data").write_bytes(data)
        for profile in ("compact", "fast-start"):
            path = tmp_path / (profile + ".hive")
            bpack._archive(stage, path, "0.39-preview", target, [], profile)
            with ZipFile(path) as z:
                assert len(z.infolist()) == 3
                key = "blobs/" + hashlib.sha256(data).hexdigest()
                assert z.read(key) == data
                stored = profile == "fast-start" and size == 10_000
                assert z.getinfo(key).compress_type == (ZIP_STORED if stored else ZIP_DEFLATED)
