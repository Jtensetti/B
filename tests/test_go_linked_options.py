"""Linked Preview builds must reject unsupported flags and avoid worker snapshots."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_go_host_selection import call, module, program, ref

from b_lang import (
    bpack,
    bpack_go_native,
    bpack_host_build,
    cli,
    editions,
    goadapter,
    gometa,
)
from b_lang.types import BError


@pytest.mark.parametrize(
    "extra",
    [
        ["--go-native"],
        ["--target", "bpack"],
        ["--target", "py"],
        ["--node-only"],
        ["--native-provider", "m=x"],
        ["--self-contained"],
        ["--with", "change.bee"],
        ["--include-python", "json"],
        ["--include-npm", "dep"],
        ["--jvm-runtime", "java"],
        ["--requires", "service"],
        ["--print-workflow-receipt"],
    ],
)
def test_go_linked_cli_incompatible_options(extra, monkeypatch, capsys):
    monkeypatch.setattr(bpack, "build", lambda *a, **k: pytest.fail("unexpected build"))
    with pytest.raises(SystemExit) as exc:
        cli.main(
            ["build", "example.bee", "--edition", "0.39-preview", "--target", "hive", "--go-linked", *extra]
        )
    assert exc.value.code == 2 and "error:" in capsys.readouterr().err


@pytest.mark.parametrize(
    "edition,options",
    [
        ("0.38", {}),
        ("0.39-preview", {"go_native": True}),
        ("0.39-preview", {"modules": ["json"]}),
    ],
)
def test_go_linked_api_rejects_before_compilation(tmp_path, monkeypatch, edition, options):
    source = tmp_path / "input.bee"
    source.write_text("print 1\n", encoding="utf-8")
    monkeypatch.setattr(editions, "invoke", lambda *a, **k: pytest.fail("unexpected compilation"))
    with pytest.raises(BError, match="E_GO_"):
        bpack.build(source, None, edition, go_linked=True, **options)
    assert not source.with_suffix(".hive").exists()


def test_linked_selection_is_static_and_bypasses_workers(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("unexpected worker build")

    monkeypatch.setattr(goadapter, "host_for_snapshot", unexpected)
    monkeypatch.setattr(goadapter, "combined_snapshot", unexpected)
    monkeypatch.setattr(gometa, "ensure_binary", unexpected)
    monkeypatch.setattr(bpack_host_build, "_build_go_catalog", unexpected)
    ir = program(
        [
            module("b", "bytes"),
            module("s", "strings"),
            module("unused", "sort"),
            {"op": "print", "expression": call("b", "bytes", "nullable.Cut")},
            {"op": "print", "expression": call("s", "strings", "outputs.Join")},
        ],
        "bytes.nullable.Cut",
        "strings.outputs.Join",
    )
    calls = {row["path"] for row in ir["foreign_symbols"]}
    assert bpack_host_build._go_snapshot_members(ir, calls) == {
        "bytes": {"nullable.Cut"},
        "strings": {"outputs.Join"},
        "sort": set(),
    }
    bpack_host_build.seal_hosts(ir, tmp_path, preview=True, go_linked=True)
    root = tmp_path / "hosts"
    assert list(root.iterdir()) == [root / "hosts.json"]
    assert json.loads((root / "hosts.json").read_bytes()) == {
        "go:bytes": "go-linked",
        "go:strings": "go-linked",
    }


@pytest.mark.parametrize("namespace", ["nullable", "outputs"])
def test_dotted_go_import_cannot_be_confused_with_a_namespace(tmp_path, namespace):
    dotted = "./local." + namespace
    ir = program(
        [module("p", "./local"), module("q", dotted), {"op": "print", "expression": call("q", dotted, "Read")}],
        dotted + ".Read",
    )
    with pytest.raises(BError, match="E_GO_LINKED"):
        bpack_host_build.seal_hosts(ir, tmp_path, preview=True, go_linked=True)


@pytest.mark.parametrize("escaped", [True, False])
def test_linked_build_rejects_escaping_modules_and_catalog_calls(tmp_path, escaped):
    expression = ref("s") if escaped else call("s", "strings", "ToUpper")
    ir = program([module("s", "strings"), {"op": "print", "expression": expression}], "strings.ToUpper")
    with pytest.raises(BError, match="E_GO_LINKED") as error:
        bpack_host_build.seal_hosts(ir, tmp_path, preview=True, go_linked=True)
    assert ("strings" if escaped else "strings.ToUpper") in str(error.value)
    assert not any((tmp_path / "hosts").iterdir())


def test_go_linked_forces_strict_and_passes_checked_ir(tmp_path, monkeypatch):
    source = tmp_path / "input.bee"
    source.write_text('use go:"strings" as s\nprint s.Cut("a-b", "-").v0\n', encoding="utf-8")
    ir = program([module("s", "strings")], "strings.Cut")

    def compiler(file, edition, action, flags, capture):
        assert action == "bpack" and "--strict" in flags and capture
        assert "--go-linked" in flags and "--go-native" not in flags
        stage = Path(flags[flags.index("--host-stage") + 1])
        bpack_host_build.seal_hosts(ir, stage, preview=True, go_linked=True)
        return SimpleNamespace(returncode=0, stdout=json.dumps({"bir": ir, "python": "unused"}))

    def snapshot(stage, *, ir):
        assert json.loads((stage / "program.bir").read_bytes()) == ir
        assert json.loads((stage / "hosts/hosts.json").read_bytes()) == {"go:strings": "go-linked"}
        raise BError("E_GO_LINKED", "stop before publishing")

    monkeypatch.setattr(editions, "invoke", compiler)
    monkeypatch.setattr(bpack_go_native, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(bpack_go_native, "snapshot", snapshot)
    monkeypatch.setattr(bpack, "_platform", lambda: ("linux", "amd64"))
    with pytest.raises(BError, match="stop before publishing"):
        bpack.build(source, None, "0.39-preview", go_linked=True)
    assert not source.with_suffix(".hive").exists()
