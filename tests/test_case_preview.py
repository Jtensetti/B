"""Casing in Preview uses the engine's Unicode 15 rules, not the host's."""
import json
import os
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


SOURCE = (
    "fn lower_case(s: Text) -> Text = quiet(s)\n"
    "fn upper_case(s: Text) -> Text = loud(s)\n"
    "let input: Text = read_input()\n"
    "print write_typed_json([lower_case(input), upper_case(input), quiet_text(input), loud_text(input)])\n"
)
CASES = (
    ("Straße İ 𐐀𐐨", "straße i\u0307 𐐨𐐨", "STRASSE İ 𐐀𐐀"),
    ("AΣ AΣ' AΣ'A AΣ\u0301A Σ", "aς aς' aσ'a aσ\u0301a σ", "AΣ AΣ' AΣ'A AΣ\u0301A Σ"),
    ("\u1c89\u1c8a\ua7cb\u0264", "\u1c89\u1c8a\ua7cb\u0264", "\u1c89\u1c8a\ua7cb\u0264"),
)


def run(command, data, env=None):
    out = subprocess.run(command, input=data.encode(), env=env, capture_output=True, timeout=30)
    assert (out.returncode, out.stderr) == (0, b""), out
    return json.loads(out.stdout)


def test_preview_casing_across_frontends_exports_and_offline_hive(tmp_path, frontends):
    node = shutil.which("node")
    reference, engine = frontends
    source = tmp_path / "input.bee"
    source.write_text(SOURCE, encoding="utf-8")
    outputs = {"py": tmp_path / "case.py", "hive": tmp_path / "case.hive"}
    if node:
        outputs["js"] = tmp_path / "case.cjs"
    for target, output in outputs.items():
        result = invoke(reference, source, "build", PREVIEW, "--target", target, "-o", output)
        assert result.returncode == 0, result
    for cmd in frontends:
        for original, lower, upper in CASES:
            assert run([*cmd, "run", source, "--edition", PREVIEW], original) == [lower, upper] * 2

    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TEMP=str(tmp_path))
    for original, lower, upper in CASES:
        assert run([reference[0], outputs["py"]], original) == [lower, upper] * 2
        if node:
            assert run([node, outputs["js"]], original) == [lower, upper] * 2
        assert run([*engine, "run", outputs["hive"]], original, receiver) == [lower, upper] * 2


def test_preview_web_casing_and_no_unused_casing_table(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated Web program")
    source = tmp_path / "web.bee"
    normalized = CASES[-1][1]
    source.write_text(
        "fn label(s: Text) -> Text = quiet_text(s)\n"
        'view app() = page(title: "Casing", [metric("Value", label('
        + json.dumps(normalized, ensure_ascii=True) + '))])\n',
        encoding="utf-8",
    )
    html = tmp_path / "case.html"
    reference = frontends[0]
    built = invoke(reference, source, "build", PREVIEW, "--target", "web", "-o", html)
    assert built.returncode == 0, built
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner = tmp_path / "render.cjs"
    runner.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}\n"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(JSON.stringify(root.children[0].children[0].children[1].textContent));\n",
        encoding="utf-8",
    )
    assert run([node, runner], "") == normalized
    for target, body in (("js", "print 1\n"),
                         ("web", 'view app() = page(title: "Plain", [metric("Value", "one")])\n')):
        source.write_text(body, encoding="utf-8")
        emitted = tmp_path / f"plain.{target}"
        built = invoke(reference, source, "build", PREVIEW, "--target", target, "-o", emitted)
        assert built.returncode == 0, built
        assert b"const _b_casing_data" not in emitted.read_bytes()


def test_preview_casing_preserves_frozen_lf_before_later_hooks(tmp_path, monkeypatch):
    from pathlib import Path
    from b_lang import editions

    directory = tmp_path / "b_lang"
    directory.mkdir()
    names = ("lowering_js.py", "lowering_web.py", "runtime.py", "lowering.py")
    for name in names:
        shutil.copyfile(Path(editions.__file__).parent / name, directory / name)

    original = Path.write_text

    def windows_write_text(self, text, encoding=None, errors=None, newline=None):
        return original(self, text, encoding, errors, "\r\n" if newline is None else newline)

    # Recreate Windows text-mode translation even when this test runs on Linux.
    monkeypatch.setattr(Path, "write_text", windows_write_text)
    editions._preview_case(tmp_path)
    editions._preview_text_boundaries(tmp_path)
    for name in (*names, "_preview_case.py"):
        assert b"\r" not in (directory / name).read_bytes()


def test_preview_hosted_worker_prints_utf8_to_a_legacy_codepage_pipe(tmp_path):
    import sys
    from pathlib import Path
    from b_lang import editions

    source = tmp_path / "case.bee"
    source.write_text("print quiet_text(read_input())\n", encoding="utf-8")
    worker = Path(editions.__file__).with_name("edition_worker.py")
    bootstrap = (
        "import runpy,sys; sys.stdout.reconfigure(encoding='cp1252'); "
        "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name='__main__')"
    )
    with editions.host_reader(PREVIEW) as root:
        observed = subprocess.run(
            [sys.executable, "-I", "-c", bootstrap, str(worker), str(root),
             str(source), PREVIEW, "cli", "run", str(source)],
            input="\u1c89 AΣ".encode("utf-8"), capture_output=True, timeout=30,
        )
    assert (observed.returncode, observed.stdout.splitlines(), observed.stderr) == (
        0, ["\u1c89 aς".encode("utf-8")], b"",
    ), observed
