"""Tests for B Tools 0.37.0:
- Standalone Go `bvm` enum/match, multi-module .bee imports, multiline infix, exact decimal Money
- Web ergonomic positional labels (while preserving E_A11Y)
- Immortal capsules (`b seal`), atomic verified upgrades (`b upgrade`), and `[adapters]`
- Universal library discovery (Python static re-exports + rich typing, npm `.d.ts` auto-discovery)
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
from pathlib import Path
from threading import Barrier

import pytest

from b_lang import cli, discovery, immortal, jsmeta, native
from b_lang.compiler import compile_b
from b_lang.immortal import run_capsule, seal_program, upgrade_capsule
from b_lang.lowering_js import JavaScriptLowerer
from b_lang.types import BError

ROOT = Path(__file__).resolve().parents[1]


def _bvm_build_and_run(tmp_path: Path, src: str, name: str = "prog") -> tuple[int, str, str]:
    bvm = native.engine()
    f = tmp_path / f"{name}.bee"
    f.write_text(src, encoding="utf-8")
    exe = tmp_path / name
    comp = subprocess.run([bvm, "build", str(f), "-o", str(exe)], capture_output=True, text=True)
    if comp.returncode != 0:
        return comp.returncode, comp.stdout, comp.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True)
    return run.returncode, run.stdout, run.stderr


def test_bvm_enum_exhaustive_match_and_errors(tmp_path: Path) -> None:
    rc, out, err = _bvm_build_and_run(
        tmp_path,
        'enum State { Idle, Active(Int), Err(Text) }\n'
        'fn show(s: State) -> Text pure = match s {\n'
        '    State.Idle => "idle",\n'
        '    State.Active(n) => "run:" + text(n),\n'
        '    State.Err(msg) => "err:" + msg\n'
        '}\n'
        'print show(State.Idle)\n'
        'print show(State.Active(7))\n'
        'print show(State.Err("boom"))\n',
    )
    assert rc == 0, err
    assert out == "idle\nrun:7\nerr:boom\n"

    rc_bad, _, err_bad = _bvm_build_and_run(
        tmp_path,
        'enum State { Idle, Active(Int) }\n'
        'fn show(s: State) -> Text pure = match s {\n'
        '    State.Idle => "idle"\n'
        '}\n'
        'print show(State.Idle)\n',
        name="non_exhaustive",
    )
    assert rc_bad != 0
    assert "E_EXHAUSTIVE" in err_bad


def test_bvm_multimodule_import_and_cycle_detection(tmp_path: Path) -> None:
    (tmp_path / "models.bee").write_text(
        'enum Tier { Free, Pro(Int) }\n'
        'fn price(t: Tier) -> Int pure = match t {\n'
        '    Tier.Free => 0,\n'
        '    Tier.Pro(seats) => seats * 25\n'
        '}\n',
        encoding="utf-8",
    )
    rc, out, err = _bvm_build_and_run(
        tmp_path,
        'import "./models.bee" as m\n'
        'print m.price(m.Tier.Free)\n'
        'print m.price(m.Tier.Pro(4))\n',
        name="main_mod",
    )
    assert rc == 0, err
    assert out == "0\n100\n"

    (tmp_path / "cyc_a.bee").write_text('import "./cyc_b.bee" as b\nlet a = 1\n', encoding="utf-8")
    (tmp_path / "cyc_b.bee").write_text('import "./cyc_a.bee" as a\nlet b = 2\n', encoding="utf-8")
    rc_cyc, _, err_cyc = _bvm_build_and_run(tmp_path, 'import "./cyc_a.bee" as a\nprint a.a\n', name="cyc_main")
    assert rc_cyc != 0
    assert "E_IMPORT_CYCLE" in err_cyc


def test_pure_match_scope_in_hosted_source_and_portable_bir(tmp_path, capsys):
    source = """enum Event { Count(Int), Stop }
let n = [99]
fn count(e: Event) -> Int pure = match e { Event.Count(n) => n, _ => 0 }
print count(Event.Count(7))
print count(Event.Stop)
"""
    compiled = compile_b(source)
    exec(compiled.code, {})
    assert capsys.readouterr().out == "7\n0\n"
    bvm = native.engine()
    path = tmp_path / "events.bee"
    bir = path.with_suffix(".bir")
    path.write_text(source)
    bir.write_text(json.dumps(compiled.ir.to_dict()))
    for program in (path, bir):
        run = subprocess.run([bvm, "run", program], check=True, capture_output=True, text=True)
        assert run.stdout == "7\n0\n"

    for arms, error in [
        ("Event.Count(n) => n, _ => len(n)", "E_EFFECT"),
        ("_ => 0, Event.Count(n) => n", "E_MATCH"),
        ("_(n) => 0", "E_MATCH"),
    ]:
        invalid = source.replace("Event.Count(n) => n, _ => 0", arms)
        with pytest.raises(BError, match=error):
            compile_b(invalid)
        path.write_text(invalid)
        check = subprocess.run([bvm, "check", path], capture_output=True, text=True)
        assert check.returncode != 0 and error in check.stderr


def test_decimal_text_conversion_across_backends(tmp_path, capsys):
    bvm = native.engine()
    path = tmp_path / "numbers.bee"
    source = 'print to_int(" +07 ")\nprint to_float("-2.5e1") == -25.0\n'
    compiled = compile_b(source)
    exec(compiled.code, {})
    assert capsys.readouterr().out == "7\nTrue\n"
    path.write_text(source)
    js = JavaScriptLowerer()
    for args in ([bvm, "run", path], ["node", "-e", js.lower(compiled.ir)]):
        run = subprocess.run(args, check=True, capture_output=True, text=True)
        assert run.stdout == "7\nTrue\n"
    for source in ('print to_int("3.5")', 'print to_int("1_0")', 'print to_float("")', 'print to_float("Infinity")'):
        compiled = compile_b(source)
        with pytest.raises((ValueError, RuntimeError)):
            exec(compiled.code, {})
        path.write_text(source)
        for args in ([bvm, "run", path], ["node", "-e", js.lower(compiled.ir)]):
            assert subprocess.run(args, capture_output=True).returncode != 0
    wide = compile_b('print to_int("9007199254740993")')
    run = subprocess.run(["node", "-e", js.lower(wide.ir)], capture_output=True, text=True)
    assert run.returncode != 0 and "exact range" in run.stderr


def test_exact_decimal_money_across_python_bvm_and_js(tmp_path: Path) -> None:
    src = (
        "let a = 0.1 SEK + 0.2 SEK\n"
        "let b = 1.0 SEK - 0.9 SEK\n"
        "let c = 19.99 USD * 3\n"
        "print a as SEK\n"
        "print b as SEK\n"
        "print c as USD\n"
    )
    rc_vm, out_vm, err_vm = _bvm_build_and_run(tmp_path, src, name="money_vm")
    assert rc_vm == 0, err_vm
    assert out_vm == "0.3\n0.1\n59.97\n"

    src_file = tmp_path / "money_py.bee"
    src_file.write_text(src, encoding="utf-8")
    r_py = subprocess.run([sys.executable, "-m", "b_lang.cli", "run", str(src_file)], cwd=str(ROOT), capture_output=True, text=True)
    assert r_py.returncode == 0, r_py.stderr
    assert r_py.stdout == "0.3\n0.1\n59.97\n"

    js_file = tmp_path / "money.js"
    r_js_build = subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", str(src_file), "--target", "js", "-o", str(js_file)],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    assert r_js_build.returncode == 0, r_js_build.stderr
    r_js = subprocess.run(["node", str(js_file)], capture_output=True, text=True)
    assert r_js.returncode == 0, r_js.stderr
    assert r_js.stdout == "0.3\n0.1\n59.97\n"


    rc_parse, out_parse, err_parse = _bvm_build_and_run(
        tmp_path,
        'let nums = [to_int(p) for p in split("12,8,15,5", ",")]\n'
        'print sum(nums)\n'
        'print to_float("3.5") + 1.5\n',
        name="parse_text",
    )
    assert rc_parse == 0, err_parse
    assert out_parse == "40\n5.0\n"


def test_multiline_infix_and_web_positional_labels(tmp_path: Path) -> None:
    src = (
        'record Item { id: Int, done: Bool }\n'
        'style Page { bg: hex("#f8fafc"), color: hex("#0f172a"), padding: 16 as px }\n'
        'state { q: Text = "", flag: Bool = false, item: Item = Item(1, false) }\n'
        'action set_q(s: Text) { q = s }\n'
        'action set_flag(v: Bool) { flag = v }\n'
        'action mark() { item = item with { done = true } }\n'
        'let ok = len(q) >= 0\n'
        '    and not flag\n'
        'view app() = page(title: "Demo", style: Page, [\n'
        '    input("Query", value: q, on_input: set_q),\n'
        '    toggle("Flag", checked: flag, on_toggle: set_flag),\n'
        '    button("Mark", on_click: mark),\n'
        '    metric("OK", if ok then "yes" else "no")\n'
        '])\n'
    )
    f = tmp_path / "web_ergo.bee"
    f.write_text(src, encoding="utf-8")
    out_html = tmp_path / "index.html"
    r = subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", str(f), "--strict", "--target", "web", "-o", str(out_html)],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert out_html.is_file()

    # Empty positional label MUST still fail with E_A11Y
    f_bad = tmp_path / "web_bad.bee"
    f_bad.write_text(src.replace('input("Query"', 'input(""'), encoding="utf-8")
    r_bad = subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "check", str(f_bad), "--strict"],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    assert r_bad.returncode != 0
    assert "E_A11Y" in (r_bad.stderr + r_bad.stdout)


def test_immortal_seal_rollback_and_adapter_upgrade(tmp_path: Path) -> None:
    bvm = native.engine()
    v1_src = tmp_path / "v1.bee"
    v1_src.write_text("fn tariff(n: Int) -> Int pure = n * 2\n", encoding="utf-8")
    v1_bir = tmp_path / "v1.bir"
    subprocess.run([bvm, "build", str(v1_src), "--target", "bir", "-o", str(v1_bir)], check=True)

    v2_src = tmp_path / "v2.bee"
    v2_src.write_text("fn tariff_cents(n: Int) -> Int pure = n * 200\n", encoding="utf-8")
    v2_bir = tmp_path / "v2.bir"
    subprocess.run([bvm, "build", str(v2_src), "--target", "bir", "-o", str(v2_bir)], check=True)

    client = tmp_path / "client.bee"
    original_client = "fn price(n: Int) -> Int = n\nprint price(7)\n"
    client.write_text(original_client, encoding="utf-8")
    (tmp_path / "examples.json").write_text(
        json.dumps({"rates.tariff": [{"args": [7], "output": 14}]}), encoding="utf-8"
    )
    (tmp_path / "b.toml").write_text(
        '[language]\nedition = "0.1"\n[libraries]\nrates = "v1.bir"\n'
        '[bindings]\nprice = "rates.tariff"\n[compatibility]\nexamples = "examples.json"\n',
        encoding="utf-8",
    )

    cap = tmp_path / "client.bcapsule.json"
    seal_program(client, cap)
    rc, out, err = run_capsule(cap)
    assert rc == 0 and out == "14\n", err

    # Deleting v1 library must NOT break the sealed capsule
    v1_bir.unlink()
    rc2, out2, _ = run_capsule(cap)
    assert rc2 == 0 and out2 == "14\n"

    # Upgrading directly to breaking v2 must fail safely and preserve working capsule
    cap_before = cap.read_bytes()
    rep_fail = upgrade_capsule(cap, "rates", v2_bir)
    assert rep_fail["status"] == "preserved"
    assert not rep_fail["upgraded"]
    assert cap.read_bytes() == cap_before
    assert "suggested_adapter" in rep_fail

    # Attaching a pure-B compatibility adapter upgrades with 0 bytes edited in client
    adapter = tmp_path / "rates_adapter.bee"
    adapter.write_text("fn tariff(n: Int) -> Int pure = div_euclid(upstream.tariff_cents(n), 100)\n", encoding="utf-8")
    rep_ok = upgrade_capsule(cap, "rates", v2_bir, adapter_source=adapter)
    assert rep_ok["status"] == "upgraded"
    assert rep_ok["upgraded"]
    assert client.read_text(encoding="utf-8") == original_client
    rc3, out3, err3 = run_capsule(cap)
    assert rc3 == 0 and out3 == "14\n", err3


@pytest.fixture
def capsule_delivery(tmp_path):
    bvm = native.engine()
    client = tmp_path / "client.bee"
    client.write_text("fn price(n: Int) -> Int = n\nprint price(7)\n")
    for name, expr in [("prior", "n * 2"), ("new", "n + n"), ("wrong", "n * 200")]:
        src = tmp_path / (name + ".bee")
        src.write_text(f"fn tariff(n: Int) -> Int pure = {expr}\n")
        subprocess.run([bvm, "build", src, "--target", "bir", "-o", src.with_suffix(".bir")], check=True)
    (tmp_path / "checks.json").write_text(json.dumps({"rates.tariff": [{"args": [7], "output": 14}]}))
    (tmp_path / "b.toml").write_text(
        '[language]\nedition = "0.1"\n[libraries]\nrates = "prior.bir"\n'
        '[bindings]\nprice = "rates.tariff"\n[compatibility]\nexamples = "checks.json"\n'
    )
    cap = tmp_path / "client.bcapsule.json"
    binary = tmp_path / "client.exe"
    assert cli.main(["seal", str(client), "-o", str(cap), "--native", str(binary)]) == 0
    return cap, binary


def test_capsule_cli_preserves_outputs_until_verified(capsule_delivery, tmp_path, monkeypatch, capsys):
    cap, binary = capsule_delivery
    old = cap.read_bytes(), binary.read_bytes()
    candidate = tmp_path / "new.bir"

    def upgrade(alias, provider, output):
        return cli.main(["upgrade", str(cap), "--library", f"{alias}={provider}",
                         "--native", str(output), "--json"])

    for alias, provider, output, diagnostic in [
        ("typo", candidate, binary, "E_LIBRARY"),
        ("rates", tmp_path / "wrong.bir", binary, "expected 14, observed 1400"),
        ("rates", candidate, cap, "E_OUTPUT"),
        ("rates", candidate, candidate, "E_OUTPUT"),
        ("rates", candidate, tmp_path / "client.bee", "E_OUTPUT"),
    ]:
        assert upgrade(alias, provider, output) == 1
        response = capsys.readouterr()
        assert diagnostic in response.out + response.err
        assert (cap.read_bytes(), binary.read_bytes()) == old

    replace = os.replace

    def fail_native_replace(staged, destination):
        if destination == binary:
            raise OSError("native target busy")
        replace(staged, destination)

    with monkeypatch.context() as m:
        m.setattr(immortal.os, "replace", fail_native_replace)
        assert upgrade("rates", candidate, binary) == 1
    assert "native target busy" in capsys.readouterr().out
    assert (cap.read_bytes(), binary.read_bytes()) == old
    assert run_capsule(cap)[:2] == (0, "14\n")
    assert subprocess.check_output([binary], text=True) == "14\n"

    assert upgrade("rates", candidate, binary) == 0
    assert cap.read_bytes() != old[0] and binary.read_bytes() != old[1]
    assert run_capsule(cap)[:2] == (0, "14\n")
    assert subprocess.check_output([binary], text=True) == "14\n"


def test_interrupted_native_publication_retries_without_client_edits(capsule_delivery, tmp_path):
    cap, binary = capsule_delivery
    old_binary = binary.read_bytes()
    old_cap = cap.read_bytes()
    client = tmp_path / "client.bee"
    original_source = client.read_bytes()
    # Terminate the process at the boundary between the two independent renames.
    interrupt = """
import os, sys
from pathlib import Path
from b_lang import cli
replace = os.replace
def publish(staged, destination):
    if Path(destination) == Path(sys.argv[-1]):
        os._exit(79)
    replace(staged, destination)
os.replace = publish
sys.exit(cli.main(sys.argv[1:]))
"""
    cmd = ["upgrade", str(cap), "--library", f"rates={tmp_path / 'new.bir'}", "--native", str(binary)]
    stopped = subprocess.run([sys.executable, "-c", interrupt, *cmd], cwd=ROOT, capture_output=True)
    assert stopped.returncode == 79, stopped.stderr
    assert cap.read_bytes() != old_cap and binary.read_bytes() == old_binary
    assert run_capsule(cap)[:2] == (0, "14\n")
    assert subprocess.check_output([binary], text=True) == "14\n"
    assert cli.main(cmd) == 0
    assert binary.read_bytes() != old_binary
    assert subprocess.check_output([binary], text=True) == "14\n"
    assert client.read_bytes() == original_source


def test_competing_capsule_upgrades_revalidate_current_revision(capsule_delivery, tmp_path, monkeypatch):
    cap, binary = capsule_delivery
    candidate = tmp_path / "new.bir"
    rendezvous = Barrier(2)
    publish = immortal._publish

    def simultaneous_commit(*args, **kwargs):
        rendezvous.wait(timeout=30)
        publish(*args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(immortal, "_publish", simultaneous_commit)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(upgrade_capsule, cap, "rates", candidate, native_out=binary) for _ in range(2)]
            results = [job.result(timeout=60) for job in jobs]
    assert sorted(result["status"] for result in results) == ["preserved", "upgraded"]
    assert "E_CAPSULE_CHANGED" in next(r["diagnostic"] for r in results if not r["upgraded"])
    assert upgrade_capsule(cap, "rates", candidate, native_out=binary)["upgraded"]
    assert run_capsule(cap)[:2] == (0, "14\n")


def test_python_reexport_and_npm_dts_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Python static zero-execution re-exports + rich typing
    pkg = tmp_path / "py_demo_pkg"
    pkg.mkdir()
    (pkg / "_core.py").write_text(
        "from typing import Sequence, Literal\n"
        "def norm(xs: Sequence[int | float], mode: Literal['sum', 'avg'] = 'sum') -> float:\n"
        "    return float(sum(xs))\n",
        encoding="utf-8",
    )
    (pkg / "__init__.py").write_text("from ._core import norm\n__all__ = ['norm']\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    disc = discovery.inspect_python("py_demo_pkg")
    assert "norm" in disc.reexports
    assert str(disc.reexports["norm"].params[0]) == "List[Float]"
    assert str(disc.reexports["norm"].result) == "Float"

    # 2. Automatic npm `.d.ts` discovery
    nm = tmp_path / "node_modules" / "acme-stats"
    nm.mkdir(parents=True)
    (nm / "package.json").write_text(json.dumps({"name": "acme-stats", "main": "index.js", "types": "index.d.ts"}), encoding="utf-8")
    (nm / "index.d.ts").write_text("export declare function avg2(a: number, b: number): number;\n", encoding="utf-8")
    (nm / "index.js").write_text("exports.avg2 = (a, b) => (a + b) / 2;\n", encoding="utf-8")
    dts_sigs, dts_path = jsmeta.discover_dts("acme-stats", tmp_path)
    assert dts_path and dts_path.endswith("index.d.ts")
    assert "avg2" in dts_sigs
    assert tuple(str(p) for p in dts_sigs["avg2"].params) == ("Float", "Float")
    assert str(dts_sigs["avg2"].result) == "Float"

    prog = tmp_path / "use_npm.bee"
    prog.write_text('use js:"acme-stats" as s\nprint s.avg2(10.0, 20.0)\n', encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "b_lang.cli", "check", str(prog), "--strict"], cwd=str(ROOT), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr + r.stdout


@pytest.mark.parametrize(
    "windows, winerror, failures, attempts, succeeds",
    [(True, 5, 2, 3, True), (True, 32, 2, 3, True), (True, 33, 2, 3, True),
     (True, 5, 99, 6, False), (True, 17, 99, 1, False), (False, 5, 99, 1, False)],
)
def test_native_upgrade_retries_only_temporary_windows_errors(
    capsule_delivery, tmp_path, monkeypatch, windows, winerror, failures, attempts, succeeds,
):
    cap, binary = capsule_delivery
    old_capsule, old_binary = cap.read_bytes(), binary.read_bytes()
    replace = os.replace
    renames = []
    sleeps = []

    def deny_busy_binary(staged, destination):
        if destination == binary:
            assert binary.read_bytes() == old_binary
            renames.append((staged, staged.read_bytes()))
            if len(renames) <= failures:
                error = PermissionError("test Windows file hold")
                error.winerror = winerror
                raise error
        replace(staged, destination)

    with monkeypatch.context() as m:
        m.setattr(immortal, "_WINDOWS", windows)
        m.setattr(immortal, "sleep", sleeps.append)
        m.setattr(immortal.os, "replace", deny_busy_binary)
        result = upgrade_capsule(cap, "rates", tmp_path / "new.bir", native_out=binary)

    assert len(renames) == attempts and len(set(renames)) == 1
    assert sleeps == [0.01, 0.02, 0.04, 0.08, 0.16][:attempts - 1]
    if succeeds:
        assert result["status"] == "upgraded"
        assert cap.read_bytes() != old_capsule
        assert binary.read_bytes() == renames[0][1] != old_binary
    else:
        assert result["status"] == "preserved"
        assert "test Windows file hold" in result["diagnostic"]
        assert (cap.read_bytes(), binary.read_bytes()) == (old_capsule, old_binary)
    assert run_capsule(cap)[:2] == (0, "14\n")
    assert subprocess.check_output([binary], text=True) == "14\n"


@pytest.mark.skipif(os.name != "nt", reason="requires Windows file sharing semantics")
def test_native_upgrade_waits_for_real_windows_file_handle(capsule_delivery, tmp_path, monkeypatch):
    cap, binary = capsule_delivery
    old_binary = binary.read_bytes()
    waits = []

    # Windows' regular CRT file open does not share delete access.
    with binary.open("rb") as reader:
        def release_handle(delay):
            waits.append(delay)
            reader.close()
            # Retain the real waits if another process briefly holds the file.
            real_sleep(delay)

        real_sleep = immortal.sleep
        with monkeypatch.context() as m:
            m.setattr(immortal, "sleep", release_handle)
            result = upgrade_capsule(cap, "rates", tmp_path / "new.bir", native_out=binary)

    assert waits and waits[0] == 0.01
    assert result["status"] == "upgraded"
    assert binary.read_bytes() != old_binary
    assert run_capsule(cap)[:2] == (0, "14\n")
    assert subprocess.check_output([binary], text=True) == "14\n"
