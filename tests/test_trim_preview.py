"""Preview text trimming has one meaning across the Bee targets."""
import json
import os
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


SOURCE = (
    "let field: Text = read_input()\n"
    "print write_typed_json(strip(field))\n"
    "print write_typed_json(strip_edges(field))\n"
)
CASES = (
    ("\u0085Malmö\u001c", "Malmö"),
    ("\ufeffMalmö\ufeff", "\ufeffMalmö\ufeff"),
    ("\u0085\u00a0", ""),
    (" X\u0085Y ", "X\u0085Y"),
    ("\u180eMalmö\u200b", "\u180eMalmö\u200b"),
    ("\u0085Malmö" + " " * 16384 + "Lund\u001c", "Malmö" + " " * 16384 + "Lund"),
)


def run(command, value, env=None):
    result = subprocess.run(command, input=value.encode(), env=env,
                            capture_output=True, timeout=30)
    assert result.returncode == 0 and not result.stderr, result
    return [json.loads(line) for line in result.stdout.split(b"\n") if line]


def test_preview_trim_agrees_in_host_native_js_and_hive(tmp_path, frontends):
    node = shutil.which("node")
    reference, engine = frontends
    source = tmp_path / "input.bee"
    source.write_text(SOURCE, encoding="utf-8")
    commands = [
        ([*reference, "run", source, "--edition", PREVIEW], None),
        ([*engine, "run", source, "--edition", PREVIEW], None),
    ]
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    delivery = tmp_path / "input.hive"
    built = invoke(reference, source, "build", PREVIEW, "--target", "hive", "-o", delivery)
    assert built.returncode == 0, built
    for cmd, env in commands:
        for value, expected in CASES:
            assert run(cmd, value, env) == [expected, expected]
    if node:
        js = tmp_path / "trim.cjs"
        built = invoke(reference, source, "build", PREVIEW, "--target", "js", "-o", js)
        assert built.returncode == 0, built
        for value, expected in CASES:
            assert run([node, js], value) == [expected, expected]

        legacy = tmp_path / "legacy.bee"
        value = CASES[0][0]
        legacy.write_text(
            "fn keep(value: Text) -> Text = strip(value)\n"
            "print write_typed_json(keep(" + json.dumps(value) + "))\n",
            encoding="utf-8",
        )
        old = tmp_path / "legacy.cjs"
        built = invoke(reference, legacy, "build", "0.38", "--target", "js", "-o", old)
        assert built.returncode == 0, built
        assert run([node, old], "") == [value]

    source.unlink()
    for value, expected in CASES:
        assert run([*engine, "run", delivery], value, clean) == [expected, expected]


def test_preview_trim_in_generated_web(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated Web program")
    source = tmp_path / "web.bee"
    source.write_text(
        "fn label(value: Text) -> Text = "
        'if strip(value) == "Malmö" and strip_edges(value) == "Malmö" then "ok" else "wrong"\n'
        'view app() = page(title: "Trim", [metric("Value", label('
        + json.dumps(CASES[0][0], ensure_ascii=True) + '))])\n',
        encoding="utf-8",
    )
    html = tmp_path / "trim.html"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", html)
    assert built.returncode == 0, built
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    js = tmp_path / "trim-web.cjs"
    js.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8",
    )
    result = subprocess.run([node, js], capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"ok\n", b""), result
