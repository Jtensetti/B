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


def test_dynamic_scalar_spelling_and_json_keep_the_token_kind(tmp_path, frontends, node):
    src = tmp_path / "scalar.bee"
    src.write_text("""let value: Any = read_json(next_line())
let alias = value
print alias
print write_json(alias)
print spell(alias)
print spell_value(alias)
print write_json([value, alias])
print let value = read_json(next_line()) in write_json(value)
print next_line()
""")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for wire in ('1.0', '2e3', '-0.0', '-0', '0', 'true', 'null', '"2.0"', '[1.0,2]', '{"x":1.0}'):
        value = json.loads(wire)
        text = str(value)
        encoded = json.dumps(value, separators=(",", ":"))
        core = encoded if isinstance(value, bool) else text
        spell = "none" if value is None else core
        expected = [text, encoded, spell, core, f"[{encoded},{encoded}]", "3.0", "end"]
        for command in commands:
            result = subprocess.run(command, input=f"{wire}\n3e0\nend\n", capture_output=True,
                                    text=True, timeout=30)
            assert not result.returncode and not result.stderr and result.stdout.splitlines() == expected, result


def test_dynamic_numbers_follow_dict_lookups_and_lazy_fallback(tmp_path, frontends, node):
    src = tmp_path / "lookups.bee"
    src.write_text("""let values: Dict[Text,Any] = read_json(next_line())
let key = next_line()
let found = values[key]
print found
print write_json(found)
print write_json(found ?? read_json(next_line()))
print write_json(values["absent"] ?? read_json(next_line()))
print next_line()
""")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for command in commands:
        result = subprocess.run(command, input='{"0":1.0}\n0\n2e0\nend\n',
                                capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, "1.0\n1.0\n1.0\n2.0\nend\n", ""), result


def test_explicit_numeric_widening_overrides_earlier_display_kinds(tmp_path, frontends, node):
    src = tmp_path / "typed.bee"
    src.write_text("""record Row { paid: Float, raw: Any }
record Ledger { rows: List[Row] }
let row: Row = read_json(next_line())
let ledger: Ledger = {rows = [{paid = 25, raw = 7}]}
let selected = keep_between(3, 1, 10.0)
let values: List[Float] = [selected, selected]
let fields: Dict[Text, Float] = {"a":selected}
print write_typed_json(row)
print write_typed_json(ledger)
print write_json(values)
print write_json(fields)
print selected
""")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    expected = """{"paid": 2.0, "raw": 3.0}
{"rows": [{"paid": 25.0, "raw": 7}]}
[3.0,3.0]
{"a":3.0}
3
"""
    for command in commands:
        result = subprocess.run(command, input='{"paid":2,"raw":3.0}\n',
                                capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_record_updates_copy_unmodified_kinds_and_replace_changed_ones(tmp_path, frontends, node):
    src = tmp_path / "row.bee"
    program = r'''record Row { value: Any, note: Text, rate: Float }
let row: Row = read_json("{\"value\":2.0,\"note\":\"old\",\"rate\":4.0}")
let renamed = row with {note: "new"}
let integral = renamed with {value: 2}
let restored = integral with {value: read_json("3.0"), rate: keep_between(3, 0, 10.0)}
let output = write_typed_json([row, renamed, integral, restored])
'''
    src.write_text(program + "print output\n")
    expected = json.dumps([
        {"value": 2.0, "note": "old", "rate": 4.0},
        {"value": 2.0, "note": "new", "rate": 4.0},
        {"value": 2, "note": "new", "rate": 4.0},
        {"value": 3.0, "note": "new", "rate": 3},
    ]) + "\n"
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for command in commands:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    src.write_text(program + "view app() = text(output)\n")
    html, runner = tmp_path / "app.html", tmp_path / "app.cjs"
    build(frontends, src, html, "web")
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner.write_text("""global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script, encoding="utf-8")
    result = subprocess.run([node, runner], text=True, capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
