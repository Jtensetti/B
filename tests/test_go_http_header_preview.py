"""Use ordinary Go HTTP header helpers from Bee without a network or server."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import native


def test_preview_http_header_matches_go_and_source_free_hive(tmp_path):
    if not shutil.which("go") or sys.platform != "linux":
        pytest.skip("requires Linux and Go")
    pytest.importorskip("PyInstaller")
    library = tmp_path / "response"
    library.mkdir()
    (library / "go.mod").write_text("module local/response\n\ngo 1.22\n", encoding="utf-8")
    (library / "headers.go").write_text(
        'package response\nimport ("bufio"; "net/http"; "strings")\n'
        'func Parse(text string) (http.Header, error) {\n'
        ' r,e:=http.ReadResponse(bufio.NewReader(strings.NewReader(text)),nil); if e!=nil { return nil,e };\n'
        ' defer r.Body.Close(); return r.Header,nil\n}\n'
        'func Cloned(h http.Header) http.Header { v:=h.Clone(); v["Explicit-Empty"]=[]string{}; return v }\n'
        'func Count(h http.Header) int { return len(h.Values("set-cookie")) }\n'
        'func BadList() http.Header { return http.Header{"Example": nil} }\n'
        'func BadMap() http.Header { return nil }\n'
        'func BadText() http.Header { return http.Header{"Example": {"\\xff"}} }\n', encoding="utf-8")
    direct_src, direct = tmp_path / "direct.go", tmp_path / "direct"
    direct_src.write_text(
        'package main\nimport ("bufio"; "encoding/json"; "fmt"; "net/http"; "os")\n'
        'func main(){ r,e:=http.ReadResponse(bufio.NewReader(os.Stdin),nil); if e!=nil {panic(e)};'
        'defer r.Body.Close(); h:=r.Header.Clone(); h["Explicit-Empty"]=[]string{};'
        'if e=json.NewEncoder(os.Stdout).Encode(h); e!=nil {panic(e)}; fmt.Println(len(h.Values("set-cookie"))) }\n',
        encoding="utf-8")
    subprocess.run(["go", "build", "-o", direct, direct_src], check=True, timeout=100)
    src, hive = tmp_path / "check.bee", tmp_path / "headers.hive"
    imports = 'use go:"./response" as h\n'
    program = imports + (
        'let incoming: Dict[Text, List[Text]] = h.Parse(read_input())\n'
        'let checked = h.Cloned(incoming)\n'
        'print write_typed_json(checked)\nprint h.Count(checked)\n'
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    def call(op, *flags, data=None, edition="0.39-preview"):
        return subprocess.run([sys.executable, "-m", "b_lang.cli", op, src, "--strict", "--edition", edition, *flags],
                              cwd=tmp_path, env=env, input=data, capture_output=True, timeout=180)
    def decode(stdout):
        headers, count = stdout.splitlines()
        return json.loads(headers), int(count)
    src.write_text(program, encoding="utf-8")
    cases = (
        b"HTTP/1.1 200 OK\r\nSet-Cookie: id=a; Path=/\r\nset-cookie: id=b; Path=/other\r\nX-Empty:\r\n\r\n",
        b"HTTP/1.1 302 Found\r\nLocation: /docs\r\nX-Label: one\r\nX-Label: two\r\n\r\n",
        b"HTTP/1.1 204 No Content\r\n\r\n",
    )
    answers = []
    for case in cases:
        answer = decode(subprocess.check_output([direct], input=case, timeout=10))
        live = call("run", data=case)
        assert not live.returncode and not live.stderr and decode(live.stdout) == answer, live
        answers.append(answer)
    assert answers[0] == ({"Explicit-Empty": [], "Set-Cookie": ["id=a; Path=/", "id=b; Path=/other"],
                          "X-Empty": [""]}, 2)
    assert "Set-Cookie" not in answers[1][0] and answers[1][0]["X-Label"] == ["one", "two"]
    assert call("check", edition="0.38").returncode
    for expr, diagnostic in (("h.Cloned(42)", b"E_TYPE"),
                             ("h.BadList()", b"value list cannot be nil"),
                             ("h.BadMap()", b"net/http.Header cannot be nil"),
                             ("h.BadText()", b"contains invalid UTF-8")):
        src.write_text(imports + "print " + expr + "\n", encoding="utf-8")
        bad = call("run")
        assert bad.returncode and not bad.stdout and diagnostic in bad.stderr, bad
    src.write_text(program, encoding="utf-8")
    built = call("build", "--target", "hive", "-o", hive)
    assert not built.returncode, built
    src.unlink()
    direct_src.unlink()
    shutil.rmtree(library)
    recipient = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "receive")}
    for case, answer in zip(cases, answers):
        replay = subprocess.run([native.engine(), "run", hive], input=case, env=recipient, cwd=tmp_path,
                                capture_output=True, timeout=120)
        assert not replay.returncode and not replay.stderr and decode(replay.stdout) == answer, replay
