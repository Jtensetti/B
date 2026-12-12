"""Dynamic JSON must not quietly round an identifier on JS and Web."""
import json
import shutil
import subprocess
import sys

import pytest

from test_rounding_preview import PREVIEW


@pytest.mark.parametrize("target", ["js", "web"])
def test_preview_json_preserves_or_rejects_integer_tokens(tmp_path, target):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed to exercise emitted code")
    source = tmp_path / "ledger.bee"

    def run(wire, edition):
        output = tmp_path / "app"
        source.write_text(
            "let packet: Dict[Text, Any] = read_json(" + json.dumps(wire) + ")\n"
            "let rendered = write_typed_json(packet)\n"
            + ("view app() = text(rendered)\n" if target == "web" else "print rendered\n"),
            encoding="utf-8",
        )
        built = subprocess.run(
            [sys.executable, "-m", "b_lang.cli", "build", source, "--edition", edition,
             "--target", target, "-o", output],
            capture_output=True, text=True, timeout=30,
        )
        assert built.returncode == 0, built.stderr
        script = output.read_text(encoding="utf-8")
        if target == "web":
            script = """
global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script.split("<script>", 1)[1].split("</script>", 1)[0]
        js = tmp_path / "app.cjs"
        js.write_text(script, encoding="utf-8")
        return subprocess.run([node, js], capture_output=True, text=True, timeout=30)

    quoted = 'a quote " and a backslash \\ then 9007199254740993'
    safe = {"numbers": [9007199254740991, -9007199254740991, 10**20, 1e20], quoted: quoted}
    result = run(json.dumps(safe), PREVIEW)
    assert result.returncode == 0 and json.loads(result.stdout) == safe, result.stderr

    for wire in ('{"entries":[{"id":9007199254740993}]}', '{"entries":[-9007199254740993]}'):
        result = run(wire, PREVIEW)
        assert result.returncode != 0 and result.stdout == "", result
        assert "integer cannot be represented exactly in JS" in result.stderr, result.stderr

    legacy = run('{"id":9007199254740993}', "0.38")
    assert legacy.returncode == 0 and json.loads(legacy.stdout) == {"id": 9007199254740992}

    # Binary64 stores these integers exactly, but the shortest equivalent
    # Number spelling can change the digits or turn the token into a Float.
    wide = 1000000000000000128
    values = [wide, -wide, 10**21, -(10**21), 2**100, 1e21, -1e21]
    rendered = run(json.dumps({"numbers": values}), PREVIEW)
    assert rendered.returncode == 0, rendered.stderr
    output = json.loads(rendered.stdout)["numbers"]
    assert output == values
    assert list(map(type, output)) == list(map(type, values))
