"""Go result positions survive the Preview type checker, call host and sealed Hive."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from b_lang import native
from scripts.release_interop import replay

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="Go toolchain required")


def cli(app, op, *flags, data=b"", edition="0.39-preview", timeout=240):
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
           "GOWORK": "off", "GOTOOLCHAIN": "local", "GOPROXY": "off"}
    command = [sys.executable, "-m", "b_lang.cli", op, app, "--strict", "--edition", edition, *flags]
    return subprocess.run(command, input=data, capture_output=True, timeout=timeout, cwd=app.parent, env=env)


def success(result):
    assert not result.returncode and not result.stderr, result
    return result.stdout.decode("utf-8").splitlines()


def rejected(result, message):
    assert result.returncode and not result.stdout and message in result.stderr, result
    assert b"Traceback" not in result.stderr and b"panic:" not in result.stderr, result
    assert b"Failed to execute script" not in result.stderr, result


def test_preview_real_go_multiple_results(tmp_path):
    app = tmp_path / "standard.bee"
    app.write_text('''use go:"strings" as s
use go:"math" as maths
use go:"net" as network
let parts = s.Cut("a-b-c", "-")
let before: Text = parts.v0
let after: Text = parts.v1
let found: Bool = parts.v2
let missing = s.Cut("Åä☕", "-")
let split = maths.Frexp(24.0)
let fraction: Float = split.v0
let exponent: Int = split.v1
let address = network.SplitHostPort(read_input())
print before
print after
print write_typed_json(found)
print missing.v0
print missing.v1
print write_typed_json(missing.v2)
print fraction
print exponent
print address.v0
print address.v1
''', encoding="utf-8")
    assert success(cli(app, "run", data=b"[2001:db8::1]:443")) == [
        "a", "b-c", "true", "Åä☕", "", "false", "0.75", "5", "2001:db8::1", "443"]
    rejected(cli(app, "run", data=b"localhost"), b"missing port in address")


PACKAGE = r'''package bundle

import (
    "errors"
    "math"
)

var calls int

func Read(mode string) (tag string, bytes []byte, bins map[string][]byte, ids [2]int64, note *string, ok bool, score float64, problem error) {
    calls++
    tag, bytes, bins = "Malmö", []byte{0, 255}, map[string][]byte{"å": {1, 254}}
    ids, ok, score = [2]int64{-7, 9007199254740993}, true, 3.5
    switch mode {
    case "empty":
        s := ""
        note, bytes, bins, ok = &s, []byte{}, map[string][]byte{}, false
    case "failure":
        // The trailing error takes precedence over invalid partial results.
        tag, problem = "\xff", errors.New("batch failed")
    case "bad-key":
        bins = map[string][]byte{"\xff": {1}, "\ufffd": {2}}
    case "bad-pointer":
        s := "\xff"
        note = &s
    case "nil-bytes":
        bytes = nil
    case "nan":
        score = math.NaN()
    case "nil-map":
        bins = nil
    }
    return
}

func Count() int { return calls }
func Variadic(xs ...string) (int, bool) { return len(xs), true }
func Misplaced() (error, int) { return nil, 1 }
type Secret struct{ Value int }
func Unsupported() (string, Secret) { return "hidden", Secret{} }
'''

IMPORT = 'use go:"./bundle" as lib\n'
PROGRAM = IMPORT + '''use go:"strings" as s
let key = s.Cut(read_input(), ":")
let result = lib.Read(key.v1)
let tag: Text = result.v0
let bytes: List[Int] = result.v1
let bins: Dict[Text, List[Int]] = result.v2
let ids: List[Int] = result.v3
let note: Option[Text] = result.v4
let ok: Bool = result.v5
let score: Float = result.v6
print key.v0
print tag
print write_typed_json(bytes)
print write_typed_json(bins)
print write_typed_json(ids)
print note ?? "absent"
print write_typed_json(ok)
print score
print lib.Count()
'''


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    package = root / "bundle"
    package.mkdir(parents=True)
    (package / "go.mod").write_text("module local/bundle\n\ngo 1.22\n", encoding="utf-8")
    (package / "bundle.go").write_text(PACKAGE, encoding="utf-8")
    app = root / "read.bee"
    app.write_text(PROGRAM, encoding="utf-8")
    return app


def test_preview_go_result_field_and_signature_errors(project):
    project.write_text('use go:"strings" as s\nlet p = s.Cut("a-b", "-")\nprint p.v0\n', encoding="utf-8")
    rejected(cli(project, "check", edition="0.38"), b"Cut")
    for expression, error in [
        ('let p = lib.Read("ok")\nlet bad: Text = p.v5', b"E_TYPE"),
        ('let p = lib.Read("ok")\nprint p.v7', b"v7"),
        ('let p = lib.Read("ok")\nprint p.tag', b"tag"),
        ("print lib.Read(42)", b"E_TYPE"),
        ('print lib.Variadic("x")', b"Variadic"),
        ("print lib.Misplaced()", b"Misplaced"),
        ("print lib.Unsupported()", b"Unsupported"),
    ]:
        project.write_text(IMPORT + expression + "\n", encoding="utf-8")
        rejected(cli(project, "check"), error)


def check_cases(invoke):
    for data, values in [
        (b"invoice:ok", ["invoice", "Malmö", [0, 255], {"å": [1, 254]}, [-7, 9007199254740993], "absent", True, 3.5, 1]),
        (b"entry:empty", ["entry", "Malmö", [], {}, [-7, 9007199254740993], "", False, 3.5, 1]),
    ]:
        rows = success(invoke(data))
        assert len(rows) == 9
        actual = rows[:2] + [json.loads(row) for row in rows[2:5]]
        actual.extend((rows[5], json.loads(rows[6]), float(rows[7]), int(rows[8])))
        assert actual == values
        assert type(actual[6]) is bool
    for data, error in [
        (b"x:failure", b".Read: batch failed"),
        (b"x:bad-key", b"invalid UTF-8"),
        (b"x:bad-pointer", b"invalid UTF-8"),
        (b"x:nil-bytes", b"Expected List[Int] at boundary"),
        (b"x:nil-map", b"Expected Dict[Text, List[Int]] at boundary"),
        (b"x:nan", b"NaN"),
    ]:
        fault = invoke(data)
        rejected(fault, error)
        assert fault.returncode == 1 and fault.stderr.startswith(b"B run: "), fault
        assert len(fault.stderr.splitlines()) == 1, fault


def test_preview_local_go_multiple_results(project):
    # Bound the wait for a diagnostic if the Go JSON encoder rejects NaN.
    check_cases(lambda data: cli(project, "run", data=data, timeout=30 if data == b"x:nan" else 240))


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="hosted Hive requires Linux or macOS")
def test_preview_go_multiple_results_in_source_free_hive(project, tmp_path):
    pytest.importorskip("PyInstaller")
    archive = tmp_path / "result.hive"
    built = cli(project, "build", "--target", "hive", "-o", archive)
    assert not built.returncode, built
    engine = Path(native.engine()).resolve()
    receipt = hashlib.sha256(archive.read_bytes()).hexdigest()
    shutil.rmtree(project.parent)
    check_cases(lambda data: replay(engine, archive, receipt, data, managed=True))
    rejected(replay(engine, archive, "0" * 64, b"invoice:ok", managed=True), b"SHA-256 mismatch")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == receipt
