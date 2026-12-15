"""Preview native Go Hives keep typed call behavior without a Python runtime."""
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from test_go_multi_result_preview import cli, rejected, success

from b_lang import native
from scripts.release_interop import replay

pytestmark = pytest.mark.skipif(sys.platform not in ("linux", "darwin") or not shutil.which("go"),
                                reason="native Go Hive requires Linux or macOS and Go")


PACKAGE = '''package ledger

import "errors"

var calls int

func Next(key int64, mode string) (int64, int, error) {
    calls++
    if mode == "fail" {
        return -1, calls, errors.New("ticket refused")
    }
    return key + 2, calls, nil
}

func Count() int { return calls }
'''

PROGRAM = '''use go:"bytes" as octets
use go:"strings" as str
use go:"sort" as order
use go:"math" as maths
use go:"net" as network
use go:"./ledger" as book
foreign network.SplitHostPort(Text) -> Option[Record[v0[Text], v1[Text]]] on error
let parts = str.Cut(read_input(), "|")
let raw = octets.Cut([0, 58, 255], [58])
let address = network.SplitHostPort(parts.v1)
let ranked = order.outputs.Ints([2, -1, 2, 0])
let split = maths.Modf(-0.25)
let first = book.Next(9007199254740993, "open")
let second = book.Next(first.v0, parts.v0)
print str.ToUpper(parts.v0)
print write_typed_json(parts)
print write_typed_json(raw)
print write_typed_json(address)
print write_typed_json(ranked)
print write_typed_json(maths.Signbit(split.v0))
print write_typed_json(split.v1)
print write_typed_json(first)
print write_typed_json(second)
print book.Count()
'''


def make_project(root):
    package = root / "ledger"
    package.mkdir(parents=True)
    (package / "go.mod").write_text("module local/ledger\n\ngo 1.22\n", encoding="utf-8")
    (package / "ledger.go").write_text(PACKAGE, encoding="utf-8")
    app = root / "book.bee"
    app.write_text(PROGRAM, encoding="utf-8")
    return app


CASES = [("åland", "[::1]:443", {"v0": "::1", "v1": "443"}), ("ok", "missing", None)]


def check_client(invoke):
    outcomes = []
    for mode, endpoint, address in CASES:
        result = invoke(f"{mode}|{endpoint}".encode())
        upper, *rows = success(result)
        assert upper == mode.upper()
        assert [json.loads(row) for row in rows] == [
            {"v0": mode, "v1": endpoint, "v2": True},
            {"v0": [0], "v1": [255], "v2": True},
            address,
            {"a0": [-1, 0, 2, 2]},
            True, -0.25,
            {"v0": 9007199254740995, "v1": 1},
            {"v0": 9007199254740997, "v1": 2},
            2,
        ]
        outcomes.append(result.stdout)
    fault = invoke(b"fail|host:80")
    rejected(fault, b"ticket refused")
    return outcomes, fault.returncode, fault.stderr


def check_payload(hive):
    with zipfile.ZipFile(hive) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        assert manifest["edition"] == "0.39-preview"
        target, = manifest["targets"]
        entry = target["entry"]
        assert Path(entry).name == entry
        assert target["args"] == ["@file:program.bir", "@file:hosts/hosts.json"]
        files = {f["path"]: f for f in target["files"]}
        assert files[entry]["executable"]
        hosts = json.loads(archive.read("blobs/" + files["hosts/hosts.json"]["sha256"]))
        assert {"go:bytes", "go:strings", "go:sort", "go:math", "go:net", "go:./ledger"} <= set(hosts)
        assert hosts["go:./ledger"] != hosts["go:strings"]
        workers = {"hosts/" + name for name in hosts.values()}
        assert all(files[path]["executable"] for path in workers)
        # No Python runtime, bundled compiler or unused host payload.
        assert set(files) == {entry, "program.bir", "hosts/hosts.json"} | workers
        assert set(archive.namelist()) == {"bpack.json"} | {"blobs/" + f["sha256"] for f in files.values()}


def test_go_native_hive_matches_live_after_source_removal(tmp_path):
    app = make_project(tmp_path / "project")
    live = check_client(lambda data: cli(app, "run", data=data))
    hive = tmp_path / "tickets.hive"
    built = cli(app, "build", "--go-native", "--target", "hive", "-o", hive)
    assert not built.returncode, built
    check_payload(hive)

    engine = Path(native.engine()).resolve()
    receipt = hashlib.sha256(hive.read_bytes()).hexdigest()
    shutil.rmtree(app.parent)
    sealed = check_client(lambda data: replay(engine, hive, receipt, data, managed=True))
    assert sealed == live
    rejected(replay(engine, hive, "0" * 64, b"fail|host:80", managed=True), b"SHA-256 mismatch")
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == receipt


GO = 'use go:"strings" as s\n'


@pytest.mark.parametrize(("program", "reason"), [
    (GO + 'let alias = s\nprint alias.Cut("a-b", "-").v0', b"E_GO_NATIVE"),
    (GO + "print s.ToUpper", b"E_GO_NATIVE"),
    (GO + 'print s.Cut(42, "-").v0', b"E_TYPE"),
    ('use py:math as p\n' + GO + 'print p.sqrt(4.0)\nprint s.ToUpper("a")', b"E_GO_NATIVE"),
    ("print read_input()", b"E_GO_NATIVE"),
])
def test_go_native_rejects_unsupported_programs_without_fallback(tmp_path, program, reason):
    app = tmp_path / "unsupported.bee"
    app.write_text(program + "\n", encoding="utf-8")
    hive = tmp_path / "unsupported.hive"
    rejected(cli(app, "build", "--target", "hive", "--go-native", "-o", hive), reason)
    assert not hive.exists()


def test_go_native_replaces_checked_hosted_hive_without_changing_answers(tmp_path):
    pytest.importorskip("PyInstaller")
    source = tmp_path / "adapt.bee"
    source.write_text('use go:"strings" as words\nlet p = words.Cut(read_input(), ":")\n'
                      'print words.ToUpper(p.v0)\nprint p.v1\n', encoding="utf-8")
    cases = tmp_path / "orders.json"
    cases.write_text(json.dumps([{"stdin": "öresund:51", "stdout": "ÖRESUND\n51\n"},
                                 {"stdin": "ok:a:b", "stdout": "OK\na:b\n"},
                                 {"stdin": "missing", "stdout": "MISSING\n\n"}]), encoding="utf-8")
    previous = tmp_path / "approved.hive"
    receipt = tmp_path / "receipt.json"
    flags = ["--target", "hive", "--workflow-cases", cases, "--print-workflow-receipt"]
    first = cli(source, "build", *flags, "-o", previous)
    assert not first.returncode, first.stderr
    receipt.write_bytes(first.stdout)
    baseline = json.loads(first.stdout)
    saved = hashlib.sha256(previous.read_bytes()).hexdigest()
    assert baseline["hive_sha256"] == saved and baseline["case_count"] == 3
    candidate = tmp_path / "native.hive"
    upgrade = [*flags, "--go-native", "--workflow-baseline", previous, receipt]
    second = cli(source, "build", *upgrade, "-o", candidate)
    assert not second.returncode, second.stderr
    approved = json.loads(second.stdout)
    assert approved["cases_sha256"] == baseline["cases_sha256"]
    assert approved["hive_sha256"] == hashlib.sha256(candidate.read_bytes()).hexdigest() != saved
    # A changed release fails the same checks. Keep both qualified archives.
    source.write_text(source.read_text(encoding="utf-8").replace("p.v1", "p.v0"), encoding="utf-8")
    rejected_hive = tmp_path / "rejected.hive"
    failed = cli(source, "build", *upgrade, "-o", rejected_hive)
    assert failed.returncode and b"E_WORKFLOW_BEHAVIOR" in failed.stderr, failed
    assert not rejected_hive.exists()
    assert hashlib.sha256(previous.read_bytes()).hexdigest() == saved
    assert hashlib.sha256(candidate.read_bytes()).hexdigest() == approved["hive_sha256"]
