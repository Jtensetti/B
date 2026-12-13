"""Go result slots keep their wire policies, including fields after v9."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("go"), reason="requires Go")
def test_typed_preview_result_slots(tmp_path):
    library = tmp_path / "receipt"
    library.mkdir()
    (library / "go.mod").write_text("module local/receipt\n\ngo 1.22\n", encoding="utf-8")
    (library / "result.go").write_text(r'''package receipt
import ("fmt"; "net/url"; "time")
func Detail(mode string) (int, int, string, int, int, int, int, int, int, int, []byte, time.Time, time.Duration, url.Values, error) {
    text := "Söder"
    clock := time.Date(2026, 12, 13, 9, 8, 7, 123456789, time.FixedZone("x", 3600))
    if mode == "clock" { clock = clock.In(time.FixedZone("offset", 1)) }
    if mode == "text" || mode == "failure" { text = "\xff" }
    query := url.Values{"page": {"a", "b"}}
    if mode == "query" { query["page"] = []string{"\xff"} }
    var err error
    if mode == "failure" { err = fmt.Errorf("unavailable") }
    return 0,1,text,3,4,5,6,7,8,9,[]byte{0,255},clock,9007199254740993,query,err
}
''', encoding="utf-8")
    app = tmp_path / "slots.bee"
    app.write_text('''use go:"./receipt" as p
let data = p.Detail(read_input())
let title: Text = data.v2
let body: List[Int] = data.v10
let moment: Text = data.v11
let nanos: Int = data.v12
let query: Dict[Text, List[Text]] = data.v13
print title
print write_typed_json(body)
print moment
print nanos
print write_typed_json(query)
''', encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT))

    def run(mode):
        return subprocess.run([sys.executable, "-m", "b_lang.cli", "run", app, "--strict",
                               "--edition", "0.39-preview"], env=env, input=mode,
                              capture_output=True, timeout=180, cwd=tmp_path)

    ok = run(b"valid")
    assert ok.returncode == 0 and not ok.stderr, ok
    title, body, moment, nanos, query = ok.stdout.decode().splitlines()
    assert title == "Söder" and json.loads(body) == [0, 255]
    assert moment == "2026-12-13T09:08:07.123456789+01:00" and int(nanos) == 9007199254740993
    assert json.loads(query) == {"page": ["a", "b"]}
    for mode, reason in [(b"text", b"invalid UTF-8"), (b"clock", b"not a whole minute"),
                         (b"query", b"net/url.Values contains invalid UTF-8"), (b"failure", b"unavailable")]:
        result = run(mode)
        assert result.returncode and not result.stdout and reason in result.stderr, result


@pytest.mark.skipif(not shutil.which("go"), reason="requires Go")
def test_go_error_signatures_and_signed_zero(tmp_path):
    app = tmp_path / "policy.bee"

    def run(program):
        app.write_text(program, encoding="utf-8")
        return subprocess.run([sys.executable, "-m", "b_lang.cli", "run", app, "--strict",
                               "--edition", "0.39-preview"], env=dict(os.environ, PYTHONPATH=str(ROOT)),
                              capture_output=True, timeout=180, cwd=tmp_path)

    prefix = 'use go:"net" as network\n'
    ok = run(prefix + '''use go:"math" as maths
foreign network.SplitHostPort(Text) -> Option[Record[v0[Text], v1[Text]]] on error
let parts = maths.Modf(-0.25)
print write_typed_json(maths.Signbit(parts.v0))
print write_typed_json(parts.v1)
print write_typed_json(network.SplitHostPort("host:81"))
print write_typed_json(network.SplitHostPort("bad"))
''')
    assert not ok.returncode and not ok.stderr, ok
    assert [json.loads(row) for row in ok.stdout.splitlines()] == [
        True, -0.25, {"v0": "host", "v1": "81"}, None]
    for declaration in (
        "foreign network.Absent(Text) -> Option[Text] on error",
        "foreign network.SplitHostPort(Text) -> Option[Record[v0[Text], v1[Int]]] on error",
    ):
        result = run(prefix + declaration + '\nprint "unreachable"\n')
        assert result.returncode and not result.stdout and b"E_FOREIGN" in result.stderr, result
