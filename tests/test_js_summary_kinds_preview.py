"""A summary keeps the type of the first winning projection or its default."""
import subprocess

from test_js_integer_arithmetic_preview import node
from test_js_numeric_precision_preview import build
from test_rounding_preview import PREVIEW, frontends


SUMMARY = """let r = summarize x in [1,2] { low: min keep_between(x, 0, 10.0) default 0.0 }
let seq = [keep_between(i, 0, 10.0) for i in [3,20,1]]
let stats = summarize v in seq {
    low: min v default 0.0
    high: max v default 0.0
    below: max v where v < 10 default 0.0
    absent: min v where v < 0 default 7
    net: sum v
    n: count
}
let same = summarize item in [keep_between(3, 0, 10.0), 3.0] {
    low: min item default 0.0
    high: max item default 0.0
}
let amount = stats.below + r.low
"""
RECORD = '{"low": 1, "high": 10.0, "below": 3, "absent": 7.0, "net": 14.0, "n": 3}'


def test_summary_preserves_winning_fields_and_downstream_arithmetic(tmp_path, frontends, node):
    src = tmp_path / "report.bee"
    src.write_text(SUMMARY + """print r.low
print write_typed_json(stats)
print write_json(same)
print amount
print stats.absent + amount
print total([same.low, same.high])
let projection = summarize row in [0,1,2] {
    winner: min keep_between(as_integer(next_line()), 0, 10.0) where row > 0 default 1.0
}
print projection.winner
print next_line()
""")
    expected = '1\n' + RECORD + '\n{"low":3,"high":3}\n4\n11.0\n6\n2\nend\n'
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        build(frontends, src, dest, target)
        commands.append([node, dest])
    for command in commands:
        result = subprocess.run(command, input="20\n2\nend\n", capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_web_summary_uses_the_same_field_kinds(tmp_path, frontends, node):
    src, html, runner = [tmp_path / name for name in ("app.bee", "app.html", "app.cjs")]
    src.write_text(SUMMARY + 'view app() = text(write_typed_json(stats) + "/" + spell(amount))\n')
    build(frontends, src, html, "web")
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner.write_text("""global.document = {
  readyState: 'complete',
  getElementById() { return {replaceChildren(el) { console.log(el.textContent); }}; },
  createElement() { return {}; },
};
""" + script, encoding="utf-8")
    result = subprocess.run([node, runner], text=True, capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, RECORD + "/4\n", ""), result
