import hashlib
import json
import subprocess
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
