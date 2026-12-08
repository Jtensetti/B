"""Dictionary membership compares actual Text keys, not coerced dynamic values."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


BODY = '''let key: Any = read_json(read_input())
let selected: Option[Text] = "17"
let missing: Option[Text] = none
let allowed: Dict[Text, Bool] = {"17": true, "false": true}
print write_typed_json(key in allowed)
print write_typed_json(selected in allowed)
print write_typed_json(missing in allowed)
'''
INPUTS = [
    ('"17"', True), ('"false"', True), ('"toString"', False), ('"missing"', False),
    ('17', False), ('false', False), ('null', False), ('["17"]', False), ('{"17":true}', False),
]


def test_preview_dictionary_membership_without_key_coercion(tmp_path, frontends):
    source = tmp_path / "keys.bee"
    source.write_text(BODY, encoding="utf-8")

    def verify(command):
        for payload, found in INPUTS:
            run = subprocess.run(command, input=payload, text=True, capture_output=True, timeout=30)
            assert (run.returncode, run.stdout, run.stderr) == (0, f"{json.dumps(found)}\ntrue\nfalse\n", ""), run

    verify([*frontends[0], "run", source, "--edition", PREVIEW, "--strict"])
    verify([*frontends[1], "run", source, "--edition", PREVIEW])
    if shutil.which("node"):
        verify([*frontends[0], "run", source, "--edition", PREVIEW, "--backend", "js", "--strict"])

    archives = []
    for i, cmd in enumerate(frontends):
        archive = tmp_path / f"keys-{i}.hive"
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 0, built
        archives.append(archive)
    source.write_text('print 17 in {"17": true}\n', encoding="utf-8")
    for cmd in frontends:
        rejected = invoke(cmd, source, "check")
        assert rejected.returncode and "E_TYPE" in rejected.stderr, rejected
    # An exported Python file must also run against the installed runtime.
    source.write_text('fn check_key(x: Any) -> Bool = x in {"17": true}\n'
                      'print check_key(17)\nprint check_key("17")\n', encoding="utf-8")
    exported = tmp_path / "keys.py"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "py", "-o", exported)
    assert built.returncode == 0, built
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    emitted = subprocess.run([frontends[0][0], exported], env=env, capture_output=True, text=True, timeout=30)
    assert (emitted.returncode, emitted.stdout, emitted.stderr) == (0, "False\nTrue\n", ""), emitted

    source.unlink()
    for archive in archives:
        verify([*frontends[1], "run", archive])


def test_preview_web_dictionary_membership_uses_text_keys(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is needed to exercise generated web JavaScript")
    source = tmp_path / "web.bee"
    source.write_text(
        'fn allowed(k: Any) -> Text = if k in {"17": true} then "yes" else "no"\n'
        'view app() = page(title: "Keys", [metric("text", allowed("17")), metric("numeric", allowed(17))])\n',
        encoding="utf-8",
    )
    output = tmp_path / "keys.html"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", output)
    assert built.returncode == 0, built
    script = output.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner = tmp_path / "render.cjs"
    runner.write_text(
        """const root = makeNode();
function makeNode() {
  return { children: [], appendChild(x) { this.children.push(x); },
    append(...xs) { this.children.push(...xs); }, setAttribute() {},
    replaceChildren(...xs) { this.children = xs; } };
}
globalThis.document = { createElement: () => makeNode(), getElementById: () => root };
"""
        + script
        + "\nconsole.log(JSON.stringify(root.children[0].children.map(n => n.children[1].textContent)));\n",
        encoding="utf-8",
    )
    render = subprocess.run([node, runner], capture_output=True, text=True, timeout=30)
    assert (render.returncode, render.stderr) == (0, ""), render
    assert json.loads(render.stdout) == ["yes", "no"]
