"""Checked Number exports and BigInt exports retain Bee's numeric choices."""
import subprocess

from test_js_integer_arithmetic_preview import node
from test_rounding_preview import PREVIEW, frontends, invoke


def build(frontends, src, dest, kind):
    result = invoke(frontends[0], src, "build", PREVIEW, "--target", kind, "-o", dest)
    assert not result.returncode, result


def test_checked_summary_accumulates_exact_integers_before_range_check(tmp_path, frontends, node):
    src = tmp_path / "balances.bee"
    src.write_text("""let values: List[Int] = read_json(read_input())
let stats = summarize x in values {
    n: count
    net: sum x
    eligible: sum x where x != 1
}
print write_typed_json(stats)
""")
    checked, exact = tmp_path / "js.cjs", tmp_path / "exact.cjs"
    build(frontends, src, checked, "js")
    build(frontends, src, exact, "js-exact")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    commands.append([node, exact])
    for sign in (-1, 1):
        maximum = sign * (2**53 - 1)
        for data in ([maximum, 2 * sign, -maximum, 1], [maximum, 2 * sign]):
            net = sum(data)
            eligible = sum(x for x in data if x != 1)
            expected = f'{{"n": {len(data)}, "net": {net}, "eligible": {eligible}}}\n'
            for command in commands + [[node, checked]]:
                result = subprocess.run(command, input=str(data), capture_output=True, text=True, timeout=30)
                if command[-1] == checked and abs(net) >= 2**53:
                    assert result.returncode and not result.stdout and "exact range" in result.stderr, result
                else:
                    assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_rounding_selection_and_arithmetic_keep_operand_types(tmp_path, frontends, node):
    src = tmp_path / "amount.bee"
    src.write_text("""let n = as_decimal(next_line())
print round_number(n, 2)
print round_number(-0.25, 0)
print round_number(n, 400)
print round_number(n, -400)
let x = keep_between(as_integer(next_line()), 1, 10.0)
let values = [x, x]
print total(values)
print x % 2
print x * x
print x - 1.0
print x + 3
print round_number(x, -1)
let p = 2.0
print (values[-1] ?? as_decimal(next_line())) + x
print values[2] ?? p
print next_line()
""")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for raw, x in ((3, 3), (12, 10.0)):
        expected = [2.67, -0.0, 2.675, 0.0, 2*x, x % 2, x*x, x-1.0, x+3, round(x, -1),
                    x+x, 2.0, "last"]
        for command in commands:
            result = subprocess.run(command, input=f"2.675\n{raw}\nlast\n", capture_output=True,
                                    text=True, timeout=30)
            assert result.returncode == 0 and not result.stderr, result
            assert result.stdout.splitlines() == list(map(str, expected)), result


def test_web_round_number_and_summary(tmp_path, frontends, node):
    src, html, runner = [tmp_path / name for name in ("app.bee", "app.html", "app.cjs")]
    src.write_text("""let values = [9007199254740991, 2, -9007199254740991]
let stats = summarize x in values { net: sum x }
let amount = spell(round_number(2.675, 2)) + "/" + spell(round_number(25, -1))
view app() = text(amount + "/" + write_typed_json(stats))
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
    assert (result.returncode, result.stdout, result.stderr) == (0, '2.67/20/{"net": 2}\n', ""), result


def test_total_widens_exact_prefix_once_and_concat_preserves_selected_types(tmp_path, frontends, node):
    src = tmp_path / "combined.bee"
    src.write_text("""let xs = [keep_between(i, -9007199254740990.0, 9007199254740991) for i in [9007199254740991, 2, -9007199254740991]]
let ys = [keep_between(i, -9007199254740991, 9007199254740990.0) for i in [-9007199254740991, -2, 9007199254740991]]
print total(xs)
print total(ys)
print total([1.0, 10000000000000000.0, -10000000000000000.0]) == 1.0
let a = [keep_between(3, 0, 10.0)]
let twice = a + a
print twice
print total(twice)
print a + [4.0]
print [4.0] + a
print write_typed_json(a + [4.0] + a)
print total(a + [4.0] + a)
print line_up([4.0] + twice)
print (twice + a)[-1]
print a
""")
    expected = """2.0
-2.0
True
[3, 3]
6
[3, 4.0]
[4.0, 3]
[3, 4.0, 3]
10.0
[3, 3, 4.0]
3
[3]
"""
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for command in commands:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_web_mixed_prefix_and_concatenation(tmp_path, frontends, node):
    src, html, runner = [tmp_path / name for name in ("app.bee", "app.html", "app.cjs")]
    src.write_text("""let xs = [keep_between(i, -9007199254740990.0, 9007199254740991) for i in [9007199254740991, 2, -9007199254740991]]
let a = [keep_between(3, 0, 10.0)]
let report = spell(total(xs)) + "/" + spell(total(a+a)) + "/" + write_json(a + [2.0] + a)
view app() = text(report + "/" + spell(pick_low(a)) + "/" + spell(magnitude(-4.0)))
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
    assert (result.returncode, result.stdout, result.stderr) == (0, '2.0/6/[3,2.0,3]/3/4.0\n', ""), result


def test_mixed_extrema_keep_first_value_on_ties_and_magnitude_keeps_kind(tmp_path, frontends, node):
    src = tmp_path / "extrema.bee"
    src.write_text("""let x = keep_between(as_integer(next_line()), 0, 10.0)
let y = keep_between(4, 0, 10.0)
let empty: List[Float] = []
print pick_low(x, y)
print pick_high(x, y)
print pick_low(x, 3.0)
print pick_high(3.0, x)
print pick_low([x, 3.0])
print pick_high([3.0, x])
print [pick_low([x]) ?? as_decimal(next_line())]
print pick_low(empty) ?? 1.0
print pick_high(empty)
print magnitude(-4.0)
print magnitude(-x) + 1
print write_json(magnitude(-x))
print next_line()
""")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for raw, x in ((3, 3), (12, 10.0)):
        expected = [min(x, 4), max(x, 4), min(x, 3.0), max(3.0, x), min(x, 3.0), max(3.0, x),
                    [x], 1.0, None, 4.0, abs(-x) + 1, abs(-x), "end"]
        for command in commands:
            result = subprocess.run(command, input=f"{raw}\nend\n", capture_output=True,
                                    text=True, timeout=30)
            assert not result.returncode and not result.stderr and result.stdout.splitlines() == list(map(str, expected)), result
