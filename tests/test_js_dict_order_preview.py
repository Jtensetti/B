"""Text keys keep first-insertion order through the Preview export pipeline."""
import json
import subprocess
import sys

from test_js_integer_arithmetic_preview import node
from test_rounding_preview import PREVIEW, frontends, invoke


def compare(tmp_path, frontends, node, source, expected, data=""):
    path = tmp_path / "order.bee"
    path.write_text(source, encoding="utf-8")
    commands = [[*cli, "run", path, "--edition", PREVIEW] for cli in frontends]
    for target, runtime in (("py", sys.executable), ("js", node), ("js-exact", node)):
        output = tmp_path / ("export.py" if target == "py" else target + ".cjs")
        built = invoke(frontends[0], path, "build", PREVIEW, "--target", target, "-o", output)
        assert not built.returncode, built
        commands.append([runtime, output])
    for cmd in commands:
        result = subprocess.run(cmd, input=data, text=True, capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_dict_order_survives_guards_and_comprehensions(tmp_path, frontends, node):
    source = """fn echo(d: Dict[Text, Int]) -> Dict[Text, Int] = d
let x = echo({"22": 1, "1": 2, "c": 3, "0": 4})
print labels(x)
print contents(x)
print [k for k in x]
print write_typed_json({k: v * 100 for k, v in x})
let names = ["__proto__", "toString", "constructor", "0", "__proto__"]
print write_json({name: as_integer(next_line()) for name in names})
print next_line()
"""
    expected = """['22', '1', 'c', '0']
[1, 2, 3, 4]
['22', '1', 'c', '0']
{"22": 100, "1": 200, "c": 300, "0": 400}
{"__proto__":5,"toString":2,"constructor":3,"0":4}
last
"""
    compare(tmp_path, frontends, node, source, expected, "1\n2\n3\n4\n5\nlast\n")


def test_nested_json_insertion_order_escaped_keys_and_values(tmp_path, frontends, node):
    source = """let payload = read_input()
let x: Dict[Text, Dict[Text, Text]] = read_json(payload)
print write_typed_json(x)
print write_json(read_json(payload))
print x
"""
    payload = (r'{"20" : {"__proto__":"A", "\u0032":"old", "1":"x\\\" : y", "2":"new"},'
               r'"1":{"_0":"__proto__", "":":", "0":"0", "constructor":"ok"}}')
    parsed = json.loads(payload)
    expected = (json.dumps(parsed) + "\n" + json.dumps(parsed, separators=(",", ":")) +
                "\n" + repr(parsed) + "\n")
    compare(tmp_path, frontends, node, source, expected, payload)


def test_web_keeps_text_key_order(tmp_path, frontends, node):
    src, html, runner = [tmp_path / name for name in ("app.bee", "app.html", "app.cjs")]
    src.write_text('''let input = {"2": 1, "__proto__": 2, "1": 3}
let result = {k: v for k, v in input}
view app() = text(write_typed_json(result))
''', encoding="utf-8")
    built = invoke(frontends[0], src, "build", PREVIEW, "--target", "web", "-o", html)
    assert not built.returncode, built
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner.write_text("""global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script, encoding="utf-8")
    run = subprocess.run([node, runner], text=True, capture_output=True, timeout=30)
    assert (run.returncode, run.stdout, run.stderr) == (0, '{"2": 1, "__proto__": 2, "1": 3}\n', ""), run
