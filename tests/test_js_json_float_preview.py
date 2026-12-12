"""Preview JSON keeps decimal and exponent tokens distinct from Int."""
import json
import subprocess

from test_js_integer_arithmetic_preview import node
from test_js_numeric_precision_preview import build
from test_rounding_preview import PREVIEW, frontends


ROW = "record Row { id: Option[Int], rate: Float }\n"


def test_json_float_tokens_do_not_cross_nested_int_guards(tmp_path, frontends, node):
    src = tmp_path / "input.bee"
    src.write_text(ROW + """let rows: List[Row] = read_json(read_input())
print write_typed_json(rows)
""")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for token in ("0", "null", "-2", "1.0", "1e2", "-0.0", "1.1", "true", '"1.0"'):
        wire = '[{"id":' + token + ',"rate":1e2}]'
        for command in commands:
            result = subprocess.run(command, input=wire, capture_output=True, text=True, timeout=30)
            if token in {"0", "null", "-2"}:
                expected = '[{"id": ' + token + ', "rate": 100.0}]\n'
                assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
            else:
                assert result.returncode and not result.stdout and "Int" in result.stderr, result


def test_dynamic_json_nested_floats_do_not_collide_with_user_keys(tmp_path, frontends, node):
    src = tmp_path / "input.bee"
    src.write_text("""let fields: Dict[Text,Any] = read_json(read_input())
print write_typed_json(fields)
print write_json(fields)
""")
    wire = r'{"":1e0,"1":[1,1.0,-0.0,"3e2"],"\u005f":{"":2.0},"__proto__":3.0}'
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    data = json.loads(wire)
    expected = [json.dumps(data), json.dumps(data, separators=(",", ":"))]
    for command in commands:
        result = subprocess.run(command, input=wire, capture_output=True, text=True, timeout=30)
        assert not result.returncode and not result.stderr and result.stdout.splitlines() == expected, result


def test_web_rejects_integral_float_as_int_before_render(tmp_path, frontends, node):
    src, html, runner = [tmp_path / name for name in ("app.bee", "app.html", "app.cjs")]
    for token in ("1", "1.0", "1e0"):
        wire = '{"id":' + token + ',"rate":2.0}'
        src.write_text(ROW + "let row: Row = read_json(" + json.dumps(wire) + ")\n"
                       "view app() = text(write_typed_json(row))\n")
        build(frontends, src, html, "web")
        script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
        runner.write_text("""global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script, encoding="utf-8")
        result = subprocess.run([node, runner], text=True, capture_output=True, timeout=30)
        if token == "1":
            assert (result.returncode, result.stdout, result.stderr) == (0, '{"id": 1, "rate": 2.0}\n', ""), result
        else:
            assert result.returncode and not result.stdout and "Expected Int at B boundary" in result.stderr, result
