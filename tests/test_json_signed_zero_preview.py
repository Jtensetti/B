"""New Preview JS/Web artifacts do not turn IEEE negative zero into zero."""
import json
import math
import shutil
import subprocess
import sys

import pytest


MARKER = "\x00bee:-zero"
PROGRAM = """\
record Reading { values: List[Float], labels: Dict[Text, Text] }
let row = Reading(values: [as_decimal("-0.0"), as_decimal("0.0"), 1.25],
                  labels: {MARK: MARK, "quoted": QUOTED})
let rendered = write_typed_json(row)
""".replace("MARK", json.dumps(MARKER)).replace("QUOTED", json.dumps('quote" slash\\ :-0.0 ' + MARKER))


def invoke(*args):
    return subprocess.check_output([sys.executable, "-m", "b_lang.cli", *args], text=True, timeout=30)


@pytest.mark.parametrize("target", ["js", "web"])
def test_preview_json_preserves_negative_zero_and_tag_like_text(tmp_path, target):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed to exercise emitted code")
    source = tmp_path / "reading.bee"
    source.write_text(PROGRAM + ("view app() = text(rendered)\n" if target == "web"
                                 else "print rendered\n"), encoding="utf-8")
    oracle = tmp_path / "reference.bee"
    oracle.write_text(PROGRAM + "print rendered\n", encoding="utf-8")
    reference = json.loads(invoke("run", oracle, "--edition", "0.39-preview"))
    assert math.copysign(1, reference["values"][0]) == -1
    assert reference["labels"][MARKER] == MARKER

    for edition, sign in [("0.39-preview", -1), ("0.38", 1)]:
        output = tmp_path / f"{edition}.out"
        invoke("build", source, "--edition", edition, "--target", target, "-o", output)
        if target == "web":
            script = output.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
            script = """
global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script
            output = tmp_path / f"{edition}.cjs"
            output.write_text(script, encoding="utf-8")
        actual = json.loads(subprocess.check_output([node, output], text=True, timeout=30))
        assert actual == reference
        assert math.copysign(1, actual["values"][0]) == sign
        assert math.copysign(1, actual["values"][1]) == 1
