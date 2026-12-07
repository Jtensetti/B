"""Preview compares Text by Unicode scalar value across delivery targets."""
import json
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


SOURCE = (
    'let bmp = "\\uE000"\n'
    'let bee = "🐝"\n'
    'let bumble = "🐞"\n'
    'print bmp < bee\n'
    'print pick_low(bmp, bee)\n'
    'print pick_high([bmp], [bee]) == [bee]\n'
    'print write_typed_json(line_up([bumble, bee, bmp, "a", bee + "x"]))\n'
)
EXPECTED = ["True", "\uE000", "True", ["a", "\uE000", "🐝", "🐝x", "🐞"]]


def outputs(result):
    assert result.returncode == 0 and not result.stderr, result
    lines = result.stdout.splitlines()
    return [*lines[:-1], json.loads(lines[-1])]


def test_preview_text_order_is_shared_by_host_js_and_hive(tmp_path, frontends):
    source = tmp_path / "order.bee"
    source.write_text(SOURCE, encoding="utf-8")
    for command in frontends:
        assert outputs(invoke(command, source, "run")) == EXPECTED

    node = shutil.which("node")
    if node:
        js = tmp_path / "order.cjs"
        built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", js)
        assert built.returncode == 0, built
        live = subprocess.run([node, js], capture_output=True, encoding="utf-8", timeout=30)
        assert outputs(live) == EXPECTED

        old = tmp_path / "frozen.cjs"
        built = invoke(frontends[0], source, "build", "0.38", "--target", "js", "-o", old)
        assert built.returncode == 0, built
        historical = subprocess.run([node, old], capture_output=True, encoding="utf-8", timeout=30)
        assert historical.returncode == 0 and historical.stdout.splitlines()[0] == "False", historical

    hive = tmp_path / "order.hive"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "hive", "-o", hive)
    assert built.returncode == 0, built
    source.unlink()
    replay = subprocess.run([*frontends[1], "run", hive], capture_output=True, encoding="utf-8", timeout=30)
    assert outputs(replay) == EXPECTED


def test_preview_web_text_order(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("requires Node")
    src = tmp_path / "order-web.bee"
    src.write_text(
        'fn label() -> Text = if "\\uE000" < "🐝" and pick_low("\\uE000", "🐝") == "\\uE000" '
        'then "correct" else "different"\n'
        'view app() = page(title: "Order", [metric("Value", label())])\n', encoding="utf-8")
    html = tmp_path / "order.html"
    built = invoke(frontends[0], src, "build", PREVIEW, "--target", "web", "-o", html)
    assert built.returncode == 0, built
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner = tmp_path / "web-order.cjs"
    runner.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}\n"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8")
    result = subprocess.run([node, runner], capture_output=True, encoding="utf-8", timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, "correct\n", ""), result
