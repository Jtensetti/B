"""A Preview Hive shares stateless Go code without confusing package dispatch."""
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from b_lang import native
from scripts.release_interop import replay
from test_go_multi_result_preview import cli, rejected, success


PROGRAM = '''use go:"bytes" as octets
use go:"strings" as str
use go:"encoding/ascii85" as ascii85
use go:"sort" as order
use go:"unicode/utf8" as utf
use go:"math" as maths
use go:"net" as network
let parts = str.Cut(read_input(), "|")
let raw = octets.Cut([0, 58, 255], [58])
let address = network.SplitHostPort(parts.v0)
let encoded = if parts.v1 == "bad" then [126] else [122]
let decoded = ascii85.outputs.Decode([1, 2, 3, 4], encoded, true)
let ranked = order.outputs.Ints([2, -1, 2, 0])
let rune = utf.DecodeRuneInString(parts.v1)
let fraction = maths.Frexp(24.0)
print write_typed_json(parts)
print write_typed_json(raw)
print write_typed_json(address)
print write_typed_json(decoded)
print write_typed_json(ranked)
print write_typed_json(rune)
print write_typed_json(fraction)
print str.ToUpper(parts.v1)
'''


def check_calls(invoke):
    *rows, upper = success(invoke("[::1]:443|åland".encode()))
    assert [json.loads(row) for row in rows] == [
        {"v0": "[::1]:443", "v1": "åland", "v2": True},
        {"v0": [0], "v1": [255], "v2": True},
        {"v0": "::1", "v1": "443"},
        {"v0": 4, "v1": 1, "a0": [0, 0, 0, 0], "a1": [122]},
        {"a0": [-1, 0, 2, 2]},
        {"v0": 229, "v1": 2},
        {"v0": 0.75, "v1": 5},
    ]
    assert upper == "ÅLAND"
    rejected(invoke(b"host:80|bad"), b"illegal ascii85 data at input byte 0")
    rejected(invoke(b"host|ok"), b"missing port in address")


@pytest.mark.skipif(sys.platform not in ("linux", "darwin") or not shutil.which("go"),
                    reason="hosted Go Hive requires Linux or macOS and Go")
def test_preview_shared_go_worker_in_source_free_hive(tmp_path):
    pytest.importorskip("PyInstaller")
    project = tmp_path / "project"
    project.mkdir()
    app = project / "shared.bee"
    app.write_text(PROGRAM, encoding="utf-8")
    check_calls(lambda data: cli(app, "run", data=data))
    hive = tmp_path / "shared.hive"
    built = cli(app, "build", "--target", "hive", "-o", hive)
    assert not built.returncode, built
    with zipfile.ZipFile(hive) as archive:
        target, = json.loads(archive.read("bpack.json"))["targets"]
        files = {f["path"]: f["sha256"] for f in target["files"] if f["path"].startswith("hosts/")}
        hosts = json.loads(archive.read("blobs/" + files["hosts/hosts.json"]))
    combined = {"go:" + name for name in ("bytes", "strings", "encoding/ascii85", "sort", "unicode/utf8", "math")}
    assert set(hosts) == combined | {"go:net", "go-stdlib"}
    assert {hosts[key] for key in combined} == {"go-combined"}
    assert hosts["go-stdlib"] == "go-stdlib"
    assert hosts["go:net"] not in {"go-stdlib", "go-combined"}
    assert set(files) == {"hosts/hosts.json"} | {"hosts/" + name for name in hosts.values()}

    engine = Path(native.engine()).resolve()
    receipt = hashlib.sha256(hive.read_bytes()).hexdigest()
    shutil.rmtree(project)
    check_calls(lambda data: replay(engine, hive, receipt, data, managed=True))
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == receipt
