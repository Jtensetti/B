"""Approve the same program in two transports. Refuse stale BIR or changed answers."""

import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from test_go_multi_result_preview import cli, success

from b_lang import native
from scripts.release_interop import replay

pytestmark = pytest.mark.skipif(
    sys.platform not in ("linux", "darwin") or not shutil.which("go"),
    reason="linked Go Hive requires Linux or macOS and Go",
)


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_linked_hive_migration_and_rebuild(tmp_path):
    source = tmp_path / "draft.bee"
    text = 'use go:"strings" as w\nlet p = w.Cut(read_input(), ":")\nprint p.v0\nprint p.v1\n'
    source.write_text(text, encoding="utf-8")
    cases = tmp_path / "approval.json"
    cases.write_text(
        json.dumps(
            [
                {"stdin": "å:1", "stdout": "å\n1\n"},
                {"stdin": ":a:b", "stdout": "\na:b\n"},
                {"stdin": "k", "stdout": "k\n\n"},
            ]
        ),
        encoding="utf-8",
    )
    first = tmp_path / "worker.hive"
    second = tmp_path / "linked.hive"
    receipt = tmp_path / "worker.json"
    common = ["--target", "hive", "--workflow-cases", cases, "--print-workflow-receipt"]
    worker = cli(source, "build", "--go-native", *common, "-o", first)
    success(worker)
    receipt.write_bytes(worker.stdout)
    upgrade = ["--go-linked", *common, "--workflow-baseline", first, receipt]
    linked = cli(source, "build", *upgrade, "-o", second)
    success(linked)
    pins = checksum(first), checksum(second)
    old, new = json.loads(worker.stdout), json.loads(linked.stdout)
    assert (old["hive_sha256"], new["hive_sha256"]) == pins and pins[0] != pins[1]
    assert old["case_count"] == new["case_count"] == 3
    assert old["cases_sha256"] == new["cases_sha256"]
    moved = tmp_path / "different name"
    moved.mkdir()
    duplicate = moved / source.name
    shutil.copyfile(source, duplicate)
    other = moved / "another.hive"
    success(cli(duplicate, "build", "--target", "hive", "--go-linked", "-o", other))
    assert checksum(other) == pins[1]
    source.write_text(text.replace("p.v1", "p.v0"), encoding="utf-8")
    failed = tmp_path / "failed.hive"
    refused = cli(source, "build", *upgrade, "-o", failed)
    assert refused.returncode and b"E_WORKFLOW_BEHAVIOR" in refused.stderr
    assert not failed.exists() and (checksum(first), checksum(second)) == pins
    for archive, pin in zip((first, second), pins, strict=True):
        assert success(replay(Path(native.engine()), archive, pin, b"a:c", managed=True)) == ["a", "c"]


def test_linked_hive_accepts_only_its_compiled_table(tmp_path):
    app = tmp_path / "count.bee"
    app.write_text('use go:"strings" as s\nprint s.Cut("a:b", ":").v0\n', encoding="utf-8")
    hive = tmp_path / "app.hive"
    success(cli(app, "build", "--target", "hive", "--go-linked", "-o", hive))
    (tmp_path / "hosts").mkdir()
    with zipfile.ZipFile(hive) as archive:
        (target,) = json.loads(archive.read("bpack.json"))["targets"]
        for item in target["files"]:
            assert item["path"] in ("bee-go-runner", "program.bir", "hosts/hosts.json")
            (tmp_path / item["path"]).write_bytes(archive.read("blobs/" + item["sha256"]))
    runner = tmp_path / "bee-go-runner"
    runner.chmod(0o700)
    program, hosts = tmp_path / "program.bir", tmp_path / "hosts/hosts.json"

    def check():
        return subprocess.run(
            [runner, "--check", program, hosts],
            cwd=tmp_path,
            env={"PATH": ""},
            input=b"",
            capture_output=True,
            check=False,
            timeout=30,
        )

    raw = program.read_bytes()
    success(check())
    data = json.loads(raw)
    data["foreign_symbols"][0]["signatures"][0]["result"] = "Text"
    for altered in (json.dumps(data).encode(), raw.replace(b"Cut", b"CutPrefix")):
        program.write_bytes(altered)
        result = check()
        assert result.returncode and not result.stdout and b"linked Go signature mismatch" in result.stderr
    program.write_bytes(raw)
    hosts.write_text('{"go:strings":"go-0"}', encoding="utf-8")
    result = check()
    assert result.returncode and not result.stdout and b"expected a linked Go route" in result.stderr
