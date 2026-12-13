"""Preview sealed Go workers must cover both declared and escaping calls."""
import json
import shutil
import subprocess

import pytest

from b_lang import editions, goadapter, gometa
from b_lang.bpack_host_build import seal_hosts


def module(alias, target):
    return {"op": "import", "backend": "go", "name": alias, "target": target}


def ref(alias):
    return {"op": "name", "type": "Module", "value": alias}


def call(alias, path, member):
    expr = ref(alias)
    full = "go:" + path
    for part in member.split("."):
        full += "." + part
        expr = {"op": "attr", "foreign": full, "operands": [expr], "value": part}
    return {"op": "call", "foreign": full, "operands": [expr]}


def program(statements, *paths):
    return {"statements": statements, "foreign_symbols": [{"path": "go:" + path} for path in paths]}


@pytest.fixture
def capture(tmp_path, monkeypatch):
    stub = tmp_path / "host"
    stub.write_bytes(b"worker")
    built = []

    def snapshot(path, *, members=None):
        assert members is None or (isinstance(members, frozenset) and members)
        built.append((path, members))
        return stub

    def archived(path):
        built.append((path, "archived"))
        return stub

    monkeypatch.setattr(gometa, "ensure_binary", lambda: stub)
    monkeypatch.setattr(goadapter, "host_for_snapshot", snapshot)
    monkeypatch.setattr(goadapter, "host", archived)

    def invoke(artifact, preview=True):
        seal_hosts(artifact, tmp_path, preview=preview)
        root = tmp_path / "hosts"
        hosts = json.loads((root / "hosts.json").read_bytes())
        assert all((root / name).read_bytes() == b"worker" for name in hosts.values())
        return set(hosts), built

    return invoke


@pytest.mark.parametrize(("members", "hosts", "expected"), [
    ([], set(), []),
    (["ToUpper"], {"go-stdlib"}, []),
    (["Cut"], {"go:strings"}, [("strings", {"Cut"})]),
    (["Cut", "ToUpper"], {"go:strings", "go-stdlib"}, [("strings", {"Cut"})]),
    (["Join", "outputs.Join"], {"go:strings", "go-stdlib"}, [("strings", {"outputs.Join"})]),
    (["outputs.Join"], {"go:strings"}, [("strings", {"outputs.Join"})]),
])
def test_preview_catalog_routing(capture, members, hosts, expected):
    statements = [module("s", "strings")]
    statements.extend({"op": "print", "expression": call("s", "strings", name)} for name in members)
    assert capture(program(statements, *["strings." + name for name in members])) == (hosts, expected)


def test_preview_aliases_branches_and_exact_local_package_names(capture):
    a, b = "./local", "./local.v2"
    statements = [
        module("a", a), module("also", a), module("b", b), module("spare", "./unused"),
        {"op": "fn", "requires": call("a", a, "Allowed"), "ensures": call("b", b, "Valid"),
         "expression": {"op": "conditional", "operands": [
             {"op": "literal", "value": True}, call("also", a, "Decode"), call("a", a, "outputs.Decode")]}},
    ]
    artifact = program(statements, a + ".Allowed", a + ".Decode", a + ".outputs.Decode", b + ".Valid")
    assert capture(artifact) == ({"go:" + a, "go:" + b}, [
        (a, {"Allowed", "Decode", "outputs.Decode"}), (b, {"Valid"})])


@pytest.mark.parametrize("escape", [
    ref("s"),
    {"op": "list", "operands": [ref("s")]},
    call("s", "strings", "Repeat")["operands"][0],
])
def test_escaped_catalog_package_keeps_both_workers(capture, escape):
    # Non-strict aliases do not enter foreign_symbols. A function reference
    # can also escape as a value without any declared call.
    statements = [module("s", "strings"), {"op": "let", "name": "q", "expression": escape}]
    assert capture(program(statements)) == ({"go-stdlib", "go:strings"}, [("strings", None)])


def test_uncertain_module_does_not_weaken_an_independent_package(capture):
    statements = [module("p", "./local"), module("s", "strings"),
                  {"op": "let", "name": "q", "expression": ref("p")},
                  {"op": "print", "expression": call("s", "strings", "Cut")}]
    assert capture(program(statements, "strings.Cut")) == (
        {"go:./local", "go:strings"}, [("./local", None), ("strings", {"Cut"})])


def test_synthetic_catalog_module_has_no_generated_go_package(capture):
    statements = [module("h", "crypto.sha256"), {"op": "let", "name": "alias", "expression": ref("h")}]
    assert capture(program(statements)) == ({"go-stdlib"}, [])


def test_archived_builder_keeps_full_hosts_and_unused_imports(capture):
    artifact = program([module("s", "strings"), module("p", "./local"), module("h", "encoding/hex")],
                       "strings.Cut")
    assert capture(artifact, preview=False) == (
        {"go-stdlib", "go:strings", "go:./local", "go:encoding/hex"},
        [("./local", "archived"), ("encoding/hex", "archived"), ("strings", "archived")])


@pytest.mark.skipif(not shutil.which("go"), reason="requires Go")
def test_strict_real_bir_selects_both_exact_cases_and_omits_others(tmp_path):
    source = tmp_path / "decode.bee"
    source.write_text('use go:"encoding/hex" as h\n'
                      'let pair = h.outputs.Decode([0], [52,49])\nprint pair.v0\n'
                      'print h.Decode([0], [52,49])\n', encoding="utf-8")
    built = editions.invoke(source, "0.39-preview", "bpack", ["--strict", "--host-stage", str(tmp_path)],
                            capture=True)
    assert built.returncode == 0
    symbols = json.loads(built.stdout)["bir"]["foreign_symbols"]
    assert {s["path"] for s in symbols} == {"go:encoding/hex.Decode", "go:encoding/hex.outputs.Decode"}
    root = tmp_path / "hosts"
    hosts = json.loads((root / "hosts.json").read_bytes())
    assert set(hosts) == {"go:encoding/hex"}
    requests = [{"fn": name, "args": [[0], [52, 49]]} for name in ("Decode", "outputs.Decode")]
    requests.append({"fn": "EncodeToString", "args": [[65]]})
    output = subprocess.check_output([root / hosts["go:encoding/hex"]],
                                     input=b"".join(json.dumps(row).encode() + b"\n" for row in requests),
                                     timeout=20)
    first, second, omitted = map(json.loads, output.splitlines())
    assert first["ok"] and first["value"] == 1
    assert second["ok"] and second["value"]["v0"] == 1 and second["value"]["a0"] == [65]
    assert not omitted["ok"] and "unknown function" in omitted["error"]


@pytest.mark.skipif(not shutil.which("go"), reason="requires Go")
def test_seal_rebuilds_an_incomplete_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(goadapter, "_CACHE", tmp_path / "cache")
    members = frozenset({"Cut"})
    worker = goadapter.host_for_snapshot("strings", members=members)
    expected = worker.read_bytes()
    worker.unlink()
    worker.write_bytes(b"old-incomplete-build")
    rebuilt = goadapter.host_for_snapshot("strings", members=members)
    assert rebuilt.read_bytes() == expected
    reply = subprocess.run([rebuilt], input=b'{"fn":"Cut","args":["k=v","="]}\n',
                           capture_output=True, check=True, timeout=30)
    assert json.loads(reply.stdout) == {"ok": True, "value": {"v0": "k", "v1": "v", "v2": True}}


@pytest.mark.skipif(not shutil.which("go"), reason="requires Go")
def test_chained_go_aliases_retain_the_discovered_signature(tmp_path):
    source = tmp_path / "aliases.bee"
    source.write_text('use go:"strings" as words\nlet first = words\nlet second = first\n'
                      'let p = second.Cut("left:right", ":")\nlet tail: Text = p.v1\n'
                      'print first.ToUpper(tail)\n', encoding="utf-8")
    result = editions.invoke(source, "0.39-preview", "cli", ["run", str(source), "--strict"], capture=True)
    assert not result.returncode and result.stdout.splitlines() == [b"RIGHT"]


@pytest.mark.skipif(not shutil.which("go"), reason="requires Go")
def test_reader_metadata_and_live_host_use_the_same_toolchain_key(tmp_path, monkeypatch):
    monkeypatch.setattr(goadapter, "_CACHE", tmp_path / "cache")
    monkeypatch.setattr(goadapter, "_described", {})
    # The fixture has a single Go installation. Vary the reported compiler
    # identity, retain one cache, and exercise both real generated workers.
    identity = goadapter._toolchain_key()
    seen = {}
    for key in (identity, "different-release", identity, "different-release"):
        monkeypatch.setattr(goadapter, "_toolchain_key", lambda: key)
        functions = goadapter.describe("strings")
        reader = goadapter._describe_tool(key)
        host = goadapter.host("strings")
        assert "Cut" in functions
        if key in seen:
            assert functions is seen[key][0] and (reader, host) == seen[key][1:]
        else:
            seen[key] = (functions, reader, host)
    one, two = seen.values()
    assert one[0] is not two[0] and one[1] != two[1] and one[2] != two[2]
