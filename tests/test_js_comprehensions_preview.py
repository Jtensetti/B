"""Preview JS and Web carry numeric kinds through ordered comprehensions."""
import json
import subprocess

from test_js_dict_order_preview import compare
from test_js_integer_arithmetic_preview import node
from test_js_numeric_precision_preview import build
from test_rounding_preview import frontends


def test_mixed_results_follow_each_input_even_after_filtering_and_sorting(tmp_path, frontends, node):
    src = """let xs = [keep_between(i, 1, 10.0) for i in [3,20,0]]
print xs
print [i + 1 for i in xs where i > 1]
print [spell(i) for i in xs]
print total([i for i in xs where i < 10])
print [[x*y for x in xs] for y in xs]
let ordered = line_up(xs)
print ordered
print write_json(ordered[-1])
let by_name = {spell(i): i for i in xs}
print write_typed_json({k: i+1 for k,i in by_name})
print [i for k,i in by_name]
print contents(by_name)
"""
    expected = """[3, 10.0, 1]
[4, 11.0]
['3', '10.0', '1']
4
[[9, 30.0, 3], [30.0, 100.0, 10.0], [3, 10.0, 1]]
[1, 3, 10.0]
10.0
{"3": 4, "10.0": 11.0, "1": 2}
[3, 10.0, 1]
[3, 10.0, 1]
"""
    compare(tmp_path, frontends, node, src, expected)


def test_comprehension_interleaves_predicate_and_value_and_reads_source_once(tmp_path, frontends, node):
    src = """let xs: List[Int] = read_json(next_line())
print [next_line() for i in xs where next_line() == "yes"]
print next_line()
"""
    compare(tmp_path, frontends, node, src, "['first', 'third']\nend\n",
            "[1,2,3]\nyes\nfirst\nno\nyes\nthird\nend\n")


def test_dynamic_iteration_checks_collection_and_binder_count(tmp_path, frontends, node):
    src = tmp_path / "input.bee"
    for expression, inputs in (
        ("[i for i in xs]", {"[1.0,2]": "[1.0,2]", '{"a":1,"2":3}': '["a","2"]'}),
        ("{k:v for k,v in xs}", {"[[1,2]]": None, '{"a":1.0,"2":3}': '{"a":1.0,"2":3}'}),
    ):
        src.write_text("let xs = read_json(next_line())\nprint write_json(" + expression + ")\n")
        for target in ("js", "js-exact"):
            dest = tmp_path / (target + ".cjs")
            build(frontends, src, dest, target)
            for wire, expected in {**inputs, '"ab"': None, 'null': None, 'true': None, '7': None}.items():
                result = subprocess.run([node, dest], input=wire, capture_output=True, text=True, timeout=30)
                if expected is None:
                    assert result.returncode and not result.stdout and "Invalid iteration" in result.stderr, result
                else:
                    assert (result.returncode, result.stdout, result.stderr) == (0, expected + "\n", ""), result


def test_web_preserves_mixed_list_and_dynamic_dictionary_values(tmp_path, frontends, node):
    src, html, runner = [tmp_path / name for name in ("app.bee", "app.html", "app.cjs")]
    src.write_text('let labels_in = read_json(' + json.dumps('{"name":1.0,"0":2}') + ')\n' + """\
let xs = [keep_between(i, 1, 10.0) for i in [3,20,0]]
let labels_out = {k:v for k,v in labels_in}
view app() = text(write_json([i for i in xs]) + "/" + write_json(labels_out))
""")
    build(frontends, src, html, "web")
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner.write_text("""global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script, encoding="utf-8")
    result = subprocess.run([node, runner], text=True, capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, '[3,10.0,1]/{"name":1.0,"0":2}\n', ""), result
