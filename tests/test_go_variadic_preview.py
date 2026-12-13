"""Preview passes a single explicit Bee List for the Go variadic tail."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from test_go_multi_result_preview import cli, rejected, success

from b_lang import native
from scripts.release_interop import replay

pytestmark = pytest.mark.skipif(not shutil.which("go"), reason="Go toolchain required")


PACKAGE = '''package batch

import "errors"

var calls int

func Calls() int { return calls }

func Score(base int64, values ...int64) (int64, int, error) {
    calls++
    if values == nil { return 0, calls, errors.New("list was sent as nil") }
    for i, n := range values {
        if n < 0 {
            return -1, calls, errors.New("negative score")
        }
        base += n
        values[i]++
    }
    return base, calls, nil
}

func Invert(data ...byte) {
    for i := range data {
        data[i] ^= 255
    }
}

func Flatten(groups ...[]byte) []byte {
    out := []byte{}
    for _, group := range groups {
        out = append(out, group...)
    }
    return out
}

func Untyped(values ...any) int { return len(values) }
'''

IMPORT = 'use go:"./batch" as batch\n'
PROGRAM = IMPORT + '''use go:"net/url" as url
use go:"path" as paths
let base = read_input()
let joined = url.JoinPath(base, ["old", "..", "book"])
let file = paths.outputs.Join(["docs", ".", "år"])
let values = [2, 1, 3]
let first = batch.outputs.Score(9007199254740993, values)
let empty = batch.Score(10, [])
let last = batch.Score(first.v0, if base == "fail" then [-1] else [2])
let flipped = batch.outputs.Invert([0, 1, 255])
let flat = batch.Flatten([[1, 255], [0, 128]])
print joined
print paths.Join("docs", "kept")
print write_typed_json(file)
print write_typed_json(first)
print write_typed_json(values)
print write_typed_json(empty)
print write_typed_json(last)
print write_typed_json(flipped)
print write_typed_json(flat)
print batch.Calls()
'''


@pytest.fixture
def project(tmp_path):
    package = tmp_path / "project" / "batch"
    package.mkdir(parents=True)
    (package / "go.mod").write_text("module local/batch\n\ngo 1.22\n", encoding="utf-8")
    (package / "batch.go").write_text(PACKAGE, encoding="utf-8")
    app = package.parent / "score.bee"
    app.write_text(PROGRAM, encoding="utf-8")
    return app


def check_calls(invoke):
    joined, curated, *rows = success(invoke(b"https://example.org/v1"))
    assert joined == "https://example.org/v1/book"
    assert curated == "docs/kept"
    assert [json.loads(row) for row in rows] == [
        {"v0": "docs/år", "a0": ["docs", ".", "år"]},
        {"v0": 9007199254740999, "v1": 1, "a1": [3, 2, 4]},
        [2, 1, 3],
        {"v0": 10, "v1": 2},
        {"v0": 9007199254741001, "v1": 3},
        {"a0": [255, 254, 0]},
        [1, 255, 0, 128],
        3,
    ]
    rejected(invoke(b"fail"), b"negative score")
    rejected(invoke(b"https://example.org/%zz"), b"invalid URL escape")


def test_preview_go_variadic_calls(project):
    check_calls(lambda data: cli(project, "run", data=data))


def test_preview_go_variadic_signature_checks(project):
    for call, reason in [
        ("Score(10)", b"Score"),
        ("Score(10, 2, 3)", b"Score"),
        ("Score(10, 2)", b"List[Int]"),
        ('Score(10, ["wrong"])', b"List[Int]"),
        ("Flatten([1, 2])", b"Flatten"),
        ("Untyped([1, 2])", b"E_FOREIGN"),
        ("outputs.Untyped([1])", b"E_FOREIGN"),
    ]:
        project.write_text(IMPORT + f"print batch.{call}\n", encoding="utf-8")
        rejected(cli(project, "check"), reason)
    project.write_text(IMPORT + "print batch.Flatten([[1], [2]])\n", encoding="utf-8")
    rejected(cli(project, "check", edition="0.38"), b"Flatten")


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="native Go Hive requires Linux or macOS")
def test_preview_go_variadic_calls_in_source_free_native_hive(project, tmp_path):
    hive = tmp_path / "variadic.hive"
    built = cli(project, "build", "--go-native", "--target", "hive", "-o", hive)
    assert not built.returncode, built
    engine = Path(native.engine()).resolve()
    receipt = hashlib.sha256(hive.read_bytes()).hexdigest()
    shutil.rmtree(project.parent)
    check_calls(lambda data: replay(engine, hive, receipt, data, managed=True))
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == receipt
