"""Finite Floats keep their Bee spelling when compiled to JS or Web."""
import os
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_spell_float_matches_standalone_js_and_offline_hive(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    src = tmp_path / "spell.bee"
    src.write_text(
        "let reading: Float = read_json(read_input())\n"
        "print spell(reading)\nprint spell(5.0)\nprint spell(5)\n"
        "print spell(-0.0)\nprint spell(0.0000001)\nprint spell(0.00001)\n"
        "print spell(10000000000000000.0)\n",
        encoding="utf-8",
    )
    js, frozen, hive = tmp_path / "spell.cjs", tmp_path / "frozen.cjs", tmp_path / "spell.hive"
    for edition, target, out in ((PREVIEW, "js", js), ("0.38", "js", frozen), (PREVIEW, "hive", hive)):
        built = invoke(frontends[0], src, "build", edition, "--target", target, "-o", out)
        assert not built.returncode, built
    normal = b"5.0\n5\n-0.0\n1e-07\n1e-05\n1e+16\n"
    cases = [(b"35.0", b"35.0\n"), (b"-0.0", b"-0.0\n"), (b"0.0001", b"0.0001\n")]
    def check(cmd, data, expected, env=None):
        r = subprocess.run(cmd, input=data, capture_output=True, timeout=30, env=env)
        assert (r.returncode, r.stdout, r.stderr) == (0, expected, b""), r
    for data, first in cases:
        for cmd in [*[subprocess_cmd + ["run", src, "--edition", PREVIEW] for subprocess_cmd in frontends],
                    [node, js]]:
            check(cmd, data, first + normal)
    check([node, frozen], b"35.0", b"35\n5\n5\n0\n1e-7\n0.00001\n10000000000000000\n")
    src.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        for key in ("SystemRoot", "USERPROFILE", "TMP", "TEMP"):
            if key in os.environ:
                receiver[key] = os.environ[key]
    for data, first in cases:
        check([*frontends[1], "run", hive], data, first + normal, receiver)


def test_preview_web_metric_spells_float_consistently(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to execute the generated Web script")
    src, html, script = [tmp_path / name for name in ("spell.bee", "view.html", "view.cjs")]
    src.write_text('view app() = page(title: "Reading", [metric("Value", spell(-0.0))])\n', encoding="utf-8")
    built = invoke(frontends[0], src, "build", PREVIEW, "--target", "web", "-o", html)
    assert not built.returncode, built
    content = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    script.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + content + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8",
    )
    result = subprocess.run([node, script], capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"-0.0\n", b""), result
