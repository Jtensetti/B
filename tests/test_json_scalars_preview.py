"""New Preview JSON rejects invalid Unicode without reinterpreting old builds."""
import json
import os
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


DIAGNOSTIC = b"Invalid JSON input: unpaired Unicode surrogate"
VALID = {
    rb'{"label":"\uD83d\uDe00"}': "😀",
    rb'{"label":"\ufffd"}': "�",
    '{"label":"bi 🐝"}'.encode(): "bi 🐝",
    rb'{"label":"\\ud800"}': r"\ud800",
    rb'{"label":"\\\u03bb"}': "\\λ",
}
INVALID = (
    rb'{"label":"\ud800"}',
    rb'{"label":"\udfff"}',
    rb'{"label":"\ud800x\udc00"}',
    rb'{"label":"\ud800\\udc00"}',
    rb'{"label":"\ud800\u0041"}',
    rb'{"label":"\ud800","label":"valid replacement"}',
)


def run(command, data, env=None):
    if env is None:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(command, input=data, capture_output=True, timeout=30, env=env)


def assert_boundary(command, env=None):
    for text, value in VALID.items():
        p = run(command, text, env)
        assert not p.returncode and not p.stderr and p.stdout.decode().splitlines() == [value], p
    for text in INVALID:
        p = run(command, text, env)
        assert p.returncode == 1 and not p.stdout and DIAGNOSTIC in p.stderr, p


def test_preview_json_text_at_typed_boundary_and_source_free_hive(tmp_path, frontends):
    source = tmp_path / "read.bee"
    source.write_text("record Row { label: Text }\nlet result: Row = read_json(read_input())\nprint result.label\n")
    hives = []
    for i, frontend in enumerate(frontends):
        assert_boundary([*frontend, "run", source, "--edition", PREVIEW])
        hive = tmp_path / f"report{i}.hive"
        built = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", hive)
        assert not built.returncode, built
        hives.append(hive)
    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for hive in hives:
        assert_boundary([*frontends[1], "run", hive], clean)


def test_preview_json_rejects_bad_keys_even_in_any(tmp_path, frontends):
    source = tmp_path / "key.bee"
    source.write_text("let row = read_json(read_input())\nprint \"accepted\"\n")
    for frontend in frontends:
        run_cmd = [*frontend, "run", source, "--edition", PREVIEW]
        for data in (rb'{"\ud800":1}', rb'{ "ok": [{"\udc00":null}] }'):
            r = run(run_cmd, data)
            assert r.returncode == 1 and not r.stdout and DIAGNOSTIC in r.stderr, r
        good = run(run_cmd, rb'{"\ud83d\ude00":1}')
        assert not good.returncode and good.stdout.splitlines() == [b"accepted"], good


def test_preview_generated_js_and_web_reject_unpaired_surrogates(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript and Web script")
    source = tmp_path / "read.bee"
    source.write_text("let result: Text = read_json(read_input())\nprint result\n")
    app = tmp_path / "app.cjs"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", app)
    assert not built.returncode, built
    for payload, expected in ((rb'"\ud83d\ude00"', "😀"), (rb'"\\ud800"', r"\ud800")):
        good = run([node, app], payload)
        assert not good.returncode and good.stdout.decode().splitlines() == [expected], good
    bad = run([node, app], rb'"\ud800"')
    assert bad.returncode == 1 and not bad.stdout and DIAGNOSTIC in bad.stderr, bad

    for escaped, expected in ((r'"\ud83d\ude00"', "😀"), (r'"\ud800"', None)):
        source.write_text("fn label() -> Text = read_json(" + json.dumps(escaped) + ")\n"
                          'view app() = page(title: "Reading", [metric("Value", label())])\n')
        html = tmp_path / "page.html"
        rendered = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", html)
        assert not rendered.returncode, rendered
        script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
        app.write_text(
            "const root=makeNode(); function makeNode(){return {children:[], "
            "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
            "setAttribute(){},replaceChildren(...xs){this.children=xs}};}"
            "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
            + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
            encoding="utf-8",
        )
        output = run([node, app], b"")
        if expected is None:
            assert output.returncode == 1 and not output.stdout and DIAGNOSTIC in output.stderr, output
        else:
            assert not output.returncode and output.stdout.decode().splitlines() == [expected], output


def test_frozen_native_hive_still_replays_its_original_escape_meaning(tmp_path, frontends):
    source = tmp_path / "historic.bee"
    source.write_text("let result: Text = read_json(read_input())\nprint result\n")
    hive = tmp_path / "old.hive"
    assert not invoke(frontends[1], source, "build", "0.38", "--target", "hive", "-o", hive).returncode
    source.unlink()
    r = run([*frontends[1], "run", hive], rb'"\ud800"')
    assert not r.returncode and not r.stderr and r.stdout.decode().splitlines() == ["�"], r


def test_preview_rejects_nonstandard_numbers_before_using_json(tmp_path, frontends):
    source = tmp_path / "numbers.bee"
    source.write_text('let parsed: Any = read_json(read_input())\nprint "accepted"\n')
    # The frozen Python reader accepted this extension; the historical edition
    # and old generated Python retain that behavior.
    historical = run([*frontends[0], "run", source, "--edition", "0.38"], b"NaN")
    assert not historical.returncode and historical.stdout.splitlines() == [b"accepted"], historical

    commands = [[*frontend, "run", source, "--edition", PREVIEW] for frontend in frontends]
    archives = []
    for i, frontend in enumerate(frontends):
        hive = tmp_path / f"report{i}.hive"
        built = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", hive)
        assert not built.returncode, built
        archives.append(hive)
    node = shutil.which("node")
    if node:
        js = tmp_path / "numbers.cjs"
        assert not invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", js).returncode
        commands.append([node, js])
    for command in commands:
        for data in (b"NaN", b"Infinity", b"-Infinity", b'{"value":NaN,"value":42}', b"[0,Infinity]"):
            denied = run(command, data)
            assert denied.returncode == 1 and not denied.stdout and denied.stderr, denied
            if command is commands[0]:
                assert b"non-standard numeric token" in denied.stderr
        for data in (b"null", b"2.7e4", b'["NaN","-Infinity","Infinity"]'):
            allowed = run(command, data)
            assert not allowed.returncode and allowed.stdout.splitlines() == [b"accepted"], allowed
    source.unlink()
    for hive in archives:
        assert not run([*frontends[1], "run", hive], b"0.25").returncode
        denied = run([*frontends[1], "run", hive], b'{"value":NaN,"value":42}')
        assert denied.returncode == 1 and not denied.stdout and denied.stderr, denied
