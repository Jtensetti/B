"""Preview Go post-call values are explicit and leave the Bee inputs unchanged."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from test_go_multi_result_preview import cli, rejected, success

from b_lang import native
from scripts.release_interop import replay

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="Go toolchain required")


def test_preview_go_decode_and_sort(tmp_path):
    app = tmp_path / "standard.bee"
    app.write_text('''use go:"encoding/ascii85" as ascii85
use go:"sort" as order
let buffer = [1, 2, 3, 4]
let result = ascii85.outputs.Decode(buffer, [122], true)
let written: Int = result.v0
let consumed: Int = result.v1
let decoded: List[Int] = result.a0
let encoded: List[Int] = result.a1
let items = [4, -1, 0, 4]
let ranked = order.outputs.Ints(items)
let sortedItems: List[Int] = ranked.a0
print write_typed_json(result)
print write_typed_json(buffer)
print write_typed_json(ranked)
print write_typed_json(items)
print write_typed_json(ascii85.Decode(buffer, [122], true))
''', encoding="utf-8")
    rows = success(cli(app, "run"))
    assert [json.loads(row) for row in rows] == [
        {"v0": 4, "v1": 1, "a0": [0, 0, 0, 0], "a1": [122]},
        [1, 2, 3, 4],
        {"a0": [-1, 0, 4, 4]},
        [4, -1, 0, 4],
        {"v0": 4, "v1": 1},
    ]


PACKAGE = r'''package stock

import "errors"

var calls int

func Update(mode string, counts map[string]int, delta int, label *string, body []byte) (int, string, error) {
    calls++
    counts["pear"] += delta
    delete(counts, "sold")
    *label += "ö"
    body[0] = 255
    switch mode {
    case "bad-map":
        counts["\xff"] = 1
    case "bad-pointer":
        *label = "\xff"
    case "failure":
        *label = "\xff"
        return -1, "partial", errors.New("stock rejected")
    }
    return counts["pear"], "recorded", nil
}

func Add(delta int, n *int) error {
    if n != nil {
        *n += delta
    }
    return nil
}

func First(pair [2]int, numbers []int) int {
    pair[0]++
    numbers[0]++
    return pair[0]
}

func Count() int { return calls }
'''

IMPORT = 'use go:"./stock" as stock\n'
PROGRAM = IMPORT + '''let counts = {"pear": 2, "sold": 9}
let label = "Malm"
let payload = [0, 128]
let result = stock.outputs.Update(read_input(), counts, 3, label, payload)
let total: Int = result.v0
let name: Text = result.v1
let changed: Dict[Text, Int] = result.a1
let tag: Option[Text] = result.a3
let bytes: List[Int] = result.a4
print write_typed_json(result)
print write_typed_json(counts)
print label
print write_typed_json(payload)
print stock.Count()
print write_typed_json(stock.outputs.Add(5, 0))
print write_typed_json(stock.outputs.Add(5, none))
print write_typed_json(stock.outputs.First([1, 2], [3]))
'''


@pytest.fixture
def project(tmp_path):
    package = tmp_path / "project" / "stock"
    package.mkdir(parents=True)
    (package / "go.mod").write_text("module local/stock\n\ngo 1.22\n", encoding="utf-8")
    (package / "stock.go").write_text(PACKAGE, encoding="utf-8")
    app = package.parent / "update.bee"
    app.write_text(PROGRAM, encoding="utf-8")
    return app


def test_preview_go_output_scope_and_types(project):
    call = 'let r = stock.outputs.Update("ok", {"pear": 1}, 2, "label", [1])\n'
    for field in ("a0", "a2", "a5", "v2"):
        project.write_text(IMPORT + call + f"print r.{field}\n", encoding="utf-8")
        rejected(cli(project, "check"), field.encode())
    for program, message in [
        (call + "let invalid: Text = r.a4", b"E_TYPE"),
        ("print stock.outputs.Count()", b"Count"),
        ("print stock.Add(3, 5)", b"Add"),
        ("let r = stock.outputs.First([1, 2], [3])\nprint r.a0", b"a0"),
        ("let r = stock.outputs.Add(2, 4)\nprint r.v0", b"v0"),
        ('let r = stock.Update("ok", {"pear": 1}, 2, "label", [1])\nprint r.a1', b"a1"),
    ]:
        project.write_text(IMPORT + program + "\n", encoding="utf-8")
        rejected(cli(project, "check"), message)
    project.write_text('use go:"sort" as s\nlet r = s.outputs.Ints([2, 1])\nprint r.a0\n', encoding="utf-8")
    rejected(cli(project, "check", edition="0.38"), b"E_FOREIGN")


def check_updates(invoke):
    record, counts, label, payload, calls, added, missing, first = success(invoke(b"ok"))
    assert json.loads(record) == {
        "v0": 5, "v1": "recorded", "a1": {"pear": 5}, "a3": "Malmö", "a4": [255, 128],
    }
    assert json.loads(counts) == {"pear": 2, "sold": 9}
    assert label == "Malm" and json.loads(payload) == [0, 128] and calls == "1"
    assert json.loads(added) == {"a1": 5}
    assert json.loads(missing) == {"a1": None}
    assert json.loads(first) == {"v0": 2, "a1": [4]}
    # A Go error must win over the invalid text in the partial output.
    for data, message in [(b"failure", b"stock rejected"), (b"bad-map", b"invalid UTF-8"),
                          (b"bad-pointer", b"invalid UTF-8")]:
        rejected(invoke(data), message)


def test_preview_go_local_outputs(project):
    check_updates(lambda data: cli(project, "run", data=data))


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="hosted Hive requires Linux or macOS")
def test_preview_go_outputs_in_source_free_hive(project, tmp_path):
    pytest.importorskip("PyInstaller")
    archive = tmp_path / "updates.hive"
    built = cli(project, "build", "--target", "hive", "-o", archive)
    assert not built.returncode, built
    engine = Path(native.engine()).resolve()
    receipt = hashlib.sha256(archive.read_bytes()).hexdigest()
    shutil.rmtree(project.parent)
    check_updates(lambda data: replay(engine, archive, receipt, data, managed=True))
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == receipt
