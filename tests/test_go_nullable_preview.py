"""Go nil, empty collection and error remain three different outcomes."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

import pytest
from test_go_multi_result_preview import cli, rejected, success

from b_lang import native
from scripts.release_interop import replay

pytestmark = pytest.mark.skipif(not shutil.which("go"), reason="Go toolchain required")


LIBRARY = r'''package wire

import "errors"

func Fetch(mode string) ([]byte, error) {
    switch mode {
    case "absent": return nil, nil
    case "empty": return []byte{}, nil
    case "fail": return []byte{42}, errors.New("fetch refused")
    default: return []byte{0,255}, nil
    }
}

func Groups() (map[string][][]byte, []map[string]string, [2][]int) {
    return map[string][][]byte{"x": {nil, {}, {255}}, "y":nil},
           []map[string]string{nil, {}, {"a":"å"}}, [2][]int{nil, {1}}
}

func Bad(key bool) []map[string][]string {
    if key { return []map[string][]string{{"\xff":nil}} }
    return []map[string][]string{{"x": { "ok", "\xff" }}}
}

func Scalar() int { return 1 }
'''

IMPORT = 'use go:"./wire" as data\n'
PROGRAM = IMPORT + '''use go:"bytes" as octets
use go:"strings" as str
foreign data.nullable.Fetch(Text) -> Option[Record[v0[Option[List[Int]]]]] on error
let payload = data.nullable.Fetch(read_input())
let cut = octets.nullable.Cut([65, 66], [58])
let field: Option[List[Int]] = cut.v1
let found = octets.nullable.Cut([65, 58], [58])
let groups = data.nullable.Groups()
let fixed: List[Option[List[Int]]] = groups.v2
print write_typed_json(payload)
print write_typed_json(cut)
print write_typed_json(field)
print write_typed_json(found)
print write_typed_json(octets.nullable.TrimSpace([32]))
print write_typed_json(octets.nullable.SplitN([65, 58, 66], [58], 0))
print write_typed_json(octets.nullable.SplitN([65, 58, 66], [58], 2))
print write_typed_json(str.nullable.SplitN("x:y:", ":", -1))
print write_typed_json(groups)
print write_typed_json(fixed)
'''


@pytest.fixture
def project(tmp_path):
    module = tmp_path / "source" / "wire"
    module.mkdir(parents=True)
    (module / "go.mod").write_text("module local/wire\n\ngo 1.22\n", encoding="utf-8")
    (module / "wire.go").write_text(LIBRARY, encoding="utf-8")
    app = module.parent / "read.bee"
    app.write_text(PROGRAM, encoding="utf-8")
    return app


def check_calls(invoke):
    outputs = {}
    for arg, fetch in (
        (b"absent", {"v0": None}), (b"empty", {"v0": []}),
        (b"fail", None), (b"value", {"v0": [0, 255]}),
    ):
        result = invoke(arg)
        assert [json.loads(line) for line in success(result)] == [
            fetch, {"v0": [65, 66], "v1": None, "v2": False}, None,
            {"v0": [65], "v1": [], "v2": True}, {"v0": None}, {"v0": None},
            {"v0": [[65], [66]]}, {"v0": ["x", "y", ""]},
            {"v0": {"x": [None, [], [255]], "y": None}, "v1": [None, {}, {"a": "å"}],
             "v2": [None, [1]]}, [None, [1]]]
        outputs[arg] = result.stdout
    return outputs


def test_preview_go_nullable_call(project):
    check_calls(lambda data: cli(project, "run", data=data))


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="Go Hive requires Linux or macOS")
@pytest.mark.parametrize("native_go", [True, False])
def test_go_nullable_hive_after_source_removal(project, tmp_path, native_go):
    if not native_go:
        pytest.importorskip("PyInstaller")
    hive = tmp_path / "read.hive"
    flags = ["--go-native"] if native_go else []
    result = cli(project, "build", "--target", "hive", "-o", hive, *flags)
    assert not result.returncode, result
    engine = Path(native.engine()).resolve()
    receipt = hashlib.sha256(hive.read_bytes()).hexdigest()
    shutil.rmtree(project.parent)
    check_calls(lambda data: replay(engine, hive, receipt, data, managed=True))
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == receipt


def test_go_nullable_preserves_existing_rejections(project):
    project.write_text(IMPORT + 'print data.nullable.Fetch("empty")\n', encoding="utf-8")
    rejected(cli(project, "check", edition="0.38"), b"nullable")
    for expression, error in [
        ('print data.Fetch("absent")', b"Expected List[Int]"),
        ('print data.nullable.Fetch("fail")', b"fetch refused"),
        ('print data.nullable.Bad(true)', b"invalid UTF-8"),
        ('print data.nullable.Bad(false)', b"invalid UTF-8"),
        ('print data.nullable.Scalar()', b"E_FOREIGN"),
        ('let a: List[Int] = data.nullable.Fetch("empty").v0', b"E_TYPE"),
    ]:
        project.write_text(IMPORT + expression + "\n", encoding="utf-8")
        rejected(cli(project, "run"), error)
