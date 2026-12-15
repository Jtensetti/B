"""CLI and publication checks that do not require a Go toolchain."""
import json
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from b_lang import bpack, bpack_go_native, cli, editions
from b_lang.types import BError


@pytest.mark.parametrize("extra", [
    ["--target", "bpack"], ["--target", "py"], ["--target", "native"], ["--node-only"],
    ["--native-provider", "m=x"], ["--native-examples", "cases.bee"], ["--native-example-jobs", "2"],
    ["--native-baseline", "previous.hive"], ["--native-baseline-sha256", "0" * 64],
    ["--self-contained"], ["--with", "change.bee"], ["--include-python", "json"],
    ["--include-npm", "dep"], ["--jvm-runtime", "java"], ["--requires", "service"],
    ["--workflow-baseline", "old.hive", "receipt.json"],
    ["--print-workflow-receipt"],
])
def test_go_native_cli_incompatible_options(extra, monkeypatch, capsys):
    monkeypatch.setattr(bpack, "build", lambda *a, **k: pytest.fail("unexpected build"))
    with pytest.raises(SystemExit) as exc:
        cli.main(["build", "example.bee", "--edition", "0.39-preview", "--target", "hive", "--go-native", *extra])
    assert exc.value.code == 2 and "error:" in capsys.readouterr().err


@pytest.mark.parametrize("config", [
    {"libraries": {"m": "api.comb"}}, {"adapters": {"m": "shim.bee"}},
    {"bindings": {"m": "alias"}}, {"examples": "example.bee"},
])
def test_go_native_no_silent_link_skips(config):
    with pytest.raises(BError, match="E_GO_NATIVE"):
        bpack_go_native.check_project("0.39-preview", Path("result.hive"), config)


@pytest.mark.parametrize("edition,suffix,platform", [
    ("0.38", "hive", "linux"), ("0.39-preview", "bpack", "darwin"), ("0.39-preview", "hive", "win32"),
])
def test_go_native_scope(edition, suffix, platform, monkeypatch):
    monkeypatch.setattr(bpack_go_native, "sys", SimpleNamespace(platform=platform))
    with pytest.raises(BError, match="E_GO_NATIVE"):
        bpack_go_native.check_project(edition, Path("result." + suffix), {})


@pytest.mark.parametrize("imports", [
    [], [("py", "math")], [("go", "strings"), ("js", "path")],
    [("go", "/home/user/lib")], [("go", "C:\\project\\lib")],
])
def test_go_native_only_relocatable_go_imports(imports):
    with pytest.raises(BError, match="E_GO_NATIVE"):
        bpack_go_native.check_imports({}, imports)


@pytest.mark.parametrize("outcome", ["build_error", "check_error", "unexpected_stdout", "ok"])
def test_go_native_preflight_before_publication(tmp_path, monkeypatch, outcome):
    source, target = tmp_path / "input.bee", tmp_path / "sealed.hive"
    source.write_text('use go:"strings" as s\nprint s.ToUpper("a")\n', encoding="utf-8")
    target.write_bytes(b"old delivery")
    calls = []

    def compiler(file, edition, action, flags, capture):
        assert file == source.resolve() and edition == "0.39-preview"
        assert action == "bpack" and "--strict" in flags and capture
        stage = Path(flags[flags.index("--host-stage") + 1])
        (stage / "hosts").mkdir()
        (stage / "hosts/hosts.json").write_bytes(b'{"go-stdlib":"go-stdlib"}')
        (stage / "hosts/go-stdlib").write_bytes(b"mock host")
        ir = {"statements": [{"op": "import", "backend": "go", "target": "strings"}]}
        return subprocess.CompletedProcess([], 0, json.dumps({"bir": ir, "python": "unused"}).encode())

    def run(cmd, *, cwd, env, **kwargs):
        assert target.read_bytes() == b"old delivery"
        calls.append(cmd)
        if cmd[0] == "go":
            assert cwd.name == "nativevm"
            assert {"-trimpath", "-mod=vendor", "-ldflags=-s -w", "bee_pure_runner,bee_go_host"} <= set(cmd)
            assert env["GOWORK"] == env["GOPROXY"] == "off" and env["CGO_ENABLED"] == "0"
            assert env["GOTOOLCHAIN"] == "local" and not {"GOOS", "GOARCH"} & env.keys()
            if outcome == "build_error":
                return subprocess.CompletedProcess(cmd, 1, b"", b"compiler rejected")
            cmd[cmd.index("-o") + 1].write_bytes(b"runner")
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        assert cmd == [cwd / "bee-go-runner", "--check", cwd / "program.bir", cwd / "hosts/hosts.json"]
        assert cwd.is_absolute() and cmd[2].is_file() and cmd[3].is_file() and env["PATH"] == ""
        if outcome == "check_error":
            return subprocess.CompletedProcess(cmd, 1, b"", b"invalid program")
        return subprocess.CompletedProcess(cmd, 0, b"leaked" if outcome == "unexpected_stdout" else b"", b"")

    monkeypatch.setattr(editions, "invoke", compiler)
    monkeypatch.setattr(bpack_go_native, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(bpack_go_native, "shutil", SimpleNamespace(which=lambda name: "go"))
    monkeypatch.setattr(bpack_go_native, "subprocess", SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(bpack, "_platform", lambda: ("linux", "amd64"))
    if outcome != "ok":
        with pytest.raises(BError, match="E_GO_NATIVE"):
            bpack.build(source, target, "0.39-preview", go_native=True)
        assert target.read_bytes() == b"old delivery"
        assert len(calls) == (1 if outcome == "build_error" else 2)
        return
    bpack.build(source, target, "0.39-preview", go_native=True)
    assert len(calls) == 2
    with zipfile.ZipFile(target) as hive:
        runtime, = json.loads(hive.read("bpack.json"))["targets"]
        assert runtime["entry"] == "bee-go-runner"
        assert runtime["args"] == ["@file:program.bir", "@file:hosts/hosts.json"]
        assert {f["path"] for f in runtime["files"]} == {
            "program.bir", "bee-go-runner", "hosts/hosts.json", "hosts/go-stdlib"}
