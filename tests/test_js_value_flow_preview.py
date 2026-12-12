"""Checked Number exports follow a selected value through Bee data and scopes."""
import subprocess

from test_js_integer_arithmetic_preview import node
from test_js_numeric_precision_preview import build
from test_rounding_preview import PREVIEW, frontends


def commands(tmp_path, frontends, node, source, *, web=True):
    src = tmp_path / "values.bee"
    src.write_text(source)
    for cli in frontends:
        yield [*cli, "run", src, "--edition", PREVIEW]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        yield [node, dest]
    if web:
        # Render the same scalar/text expressions, in source order.
        lines = source.splitlines()
        body = [line for line in lines if not line.startswith("print ")]
        outputs = [f"spell_value({line[6:]})" for line in lines if line.startswith("print ")]
        joined = ' + "\\n" + '.join(outputs)
        body.append(f"view app() = text({joined})")
        src.write_text("\n".join(body))
        html, runner = tmp_path / "app.html", tmp_path / "app.cjs"
        build(frontends, src, html, "web")
        script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
        runner.write_text("""global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script, encoding="utf-8")
        yield [node, runner]


def check(command, expected, data=""):
    result = subprocess.run(command, input=data, capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_record_construction_field_reads_and_recursive_conversion(tmp_path, frontends, node):
    program = """record Sample { value: Float }
record Batch { first: Sample, rows: List[Sample] }
fn render(v: Sample) -> Text = write_json(v)
fn make(n: Int) -> Sample = Sample(keep_between(n, 0, 10.0))
let item = Sample(keep_between(3, 0, 10.0))
let alias = item
let raw = Batch(first: alias, rows: [item, Sample(value: 3.0)])
let copy: Batch = raw
let updated = raw with {first: Sample(keep_between(2, 0, 10.0))}
print item.value
print raw.first.value + 1
print write_typed_json(raw)
print write_typed_json(copy)
print write_json(updated)
print write_json([entry.value for entry in raw.rows])
print render(alias)
print make(4).value
print write_json(item)
"""
    expected = """3
4
{"first": {"value": 3}, "rows": [{"value": 3}, {"value": 3.0}]}
{"first": {"value": 3.0}, "rows": [{"value": 3.0}, {"value": 3.0}]}
{"first":{"value":2},"rows":[{"value":3},{"value":3.0}]}
[3,3.0]
{"value":3.0}
4.0
{"value":3}
"""
    for command in commands(tmp_path, frontends, node, program):
        check(command, expected)


def test_enum_payloads_match_binders_and_arm_results(tmp_path, frontends, node):
    program = """enum Value { Pair(Float, Float), Empty }
let x = keep_between(4, 0, 10.0)
let raw = Value.Pair(keep_between(3, 0, 10.0), 3.0)
let checked: Value = raw
let rows = [raw, checked, Value.Empty]
let numbers = [match row { Value.Pair(a, _) => a, _ => x } for row in rows]
print write_json(raw)
print write_json(checked)
print match raw { Value.Pair(a, _) => a + 1, _ => 0.0 }
print match raw { Value.Pair(_, x) => spell(x), _ => "no" }
print write_json(numbers)
print total(numbers)
print x
"""
    expected = """{"__tag":"Pair","__args":[3,3.0]}
{"__tag":"Pair","__args":[3.0,3.0]}
4
3.0
[3,3.0,4]
10.0
4
"""
    for command in commands(tmp_path, frontends, node, program):
        check(command, expected)


def test_dynamic_function_arguments_results_and_annotations(tmp_path, frontends, node):
    program = """record Sample { value: Float }
enum V { Some(Any) }
fn choose(x: Any, y: Any, first: Bool) -> Any = if first then x else y
fn identity(v: Option[Any]) -> Option[Any] = v
fn render(v: Any) -> Text = write_json(v)
fn decimal() -> Any = read_json("4e0")
let a = read_json("3.0")
let b = keep_between(3, 0, 10.0)
let copy: Sample = Sample(b)
let wrapped: V = V.Some(identity(a))
let summary = summarize n in [1.0,2.0] { net: sum n; low: min 4.0 default 0.0 }
let amounts: List[Any] = contents(summary)
print render(choose(a, b, true))
print render(choose(a, b, false))
print render(choose(decimal(), b, true))
print write_typed_json(identity(a))
print write_json(identity(none))
print render(copy)
print render([3.0 for i in [1,2]])
print match wrapped { V.Some(payload) => render(payload) }
print write_json(amounts)
"""
    for command in commands(tmp_path, frontends, node, program):
        check(command, '3.0\n3\n4.0\n3.0\nnull\n{"value":3.0}\n[3.0,3.0]\n3.0\n[3.0,4.0]\n')


def test_delayed_int_guards_reject_float_after_dynamic_unwrapping(tmp_path, frontends, node):
    for program in (
        """fn coerce(v: Any) -> Int = v
let value = read_json("3.0")
print coerce(value)
""",
        r'''record Sample { value: Option[Int] }
let data = read_json("[{\"value\":3e0}]")
let checked: List[Sample] = data
print write_json(checked)
''',
        """let data: List[Any] = read_json("[3.0,4]")
let stats = summarize n in data { low: min n default 0 }
print write_json(stats)
""",
    ):
        for command in commands(tmp_path, frontends, node, program):
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
            assert result.returncode and not result.stdout and "Int" in result.stderr, result


def test_calls_and_variant_construction_evaluate_arguments_once(tmp_path, frontends, node):
    program = """enum Value { Both(Any, Float), Empty }
fn first(x: Any, y: Any) -> Any = x
let chosen = match Value.Both(read_json(next_line()), keep_between(as_integer(next_line()), 0, 10.0)) {
    Value.Both(a, b) => first([a,b], read_json(next_line()))
    _ => read_json(next_line())
}
print write_json(chosen)
print next_line()
"""
    for command in commands(tmp_path, frontends, node, program, web=False):
        check(command, "[3.0,3]\nend\n", "3e0\n3\n0\nend\n")


def test_web_dynamic_state_views_and_action_arguments(tmp_path, frontends, node):
    src, html, runner = [tmp_path / name for name in ("app.bee", "app.html", "app.cjs")]
    src.write_text("""state { current: Any = 1.0, previous: Any = 0, step: Int = 0 }
action assign(value: Any) {
    previous = current
    current = value
    step = step + 1
}
let shown = current
view row(value: Any) = button(write_json(value) + "/" + write_json(previous), on_click: assign(keep_between(step, 0, 1.0)))
view app() = row(shown)
""")
    build(frontends, src, html, "web")
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner.write_text("""let click;
global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {setAttribute() {}, addEventListener(event, fn) { if (event === 'click') click = fn; }}; },
};
""" + script + "\nclick(); click(); click();\n", encoding="utf-8")
    check([node, runner], "1.0/0\n0/1.0\n1/0\n1.0/1\n")
