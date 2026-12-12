"""Opt-in BigInt exports retain Bee integer values across typed boundaries."""
import json
import subprocess


from test_js_integer_arithmetic_preview import node
from test_rounding_preview import PREVIEW, frontends, invoke


def build(frontends, tmp_path, text):
    src, dest = tmp_path / "source.bee", tmp_path / "export.cjs"
    src.write_text(text, encoding="utf-8")
    result = invoke(frontends[0], src, "build", PREVIEW, "--target", "js-exact", "-o", dest)
    assert result.returncode == 0, result
    return src, dest


def compare(frontends, node, source, output, data="", valid=True):
    expected = None
    commands = [[*cli, "run", source, "--edition", PREVIEW] for cli in frontends]
    for cmd in [*commands, [node, output]]:
        result = subprocess.run(cmd, input=data, capture_output=True, text=True, timeout=30)
        if valid:
            assert result.returncode == 0 and not result.stderr, result
            if expected is None:
                expected = result.stdout
            assert result.stdout == expected, result
        else:
            assert result.returncode and not result.stdout, result
    return expected if valid else ""


def test_exact_js_balances_and_summary(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """let rows: List[Int] = read_json(read_input())
let report = summarize balance in rows {
    n: count
    debt: sum balance where balance < 0
    net: sum balance
}
print write_typed_json(report)
print write_typed_json(line_up(rows))
print total(rows)
print rows[-1] ?? 0
print count earlier x, y in rows where x == y
""")
    for rows in [[], [0, -1, 1], [2**53, 2**53 + 1, -(2**130), 2**130, 2**53], [10**100] * 4]:
        lines = compare(frontends, node, src, output, json.dumps(rows)).splitlines()
        assert json.loads(lines[0]) == dict(n=len(rows), debt=sum(x for x in rows if x < 0), net=sum(rows))
        assert json.loads(lines[1]) == sorted(rows)
        assert list(map(int, lines[2:])) == [sum(rows), rows[-1] if rows else 0, len(rows) - len(set(rows))]
    for bad in ["[1.5]", "[true]", '["123"]', "[2,3] trailing"]:
        compare(frontends, node, src, output, bad, valid=False)


def test_exact_js_operations(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """fn calculations(a: Int, b: Int) -> List[Int] =
  [a + b, a - b, a * b, a % b, divide_euclidean(a, b), euclidean_leftover(a, b), signed_leftover(a, b)]
let n = as_integer(read_input())
print write_typed_json(calculations(n, -13))
print round_number(n, -2)
print round_number(n, -10000000000000000000000)
print total([n + i for i in steps(4)])
print round_down(-9007199254740992.0)
""")
    for n in (10**35 + 150, 2**63 - 1, -2**100, -9999999999999999999950):
        lines = compare(frontends, node, src, output, str(n)).splitlines()
        assert json.loads(lines[0])[:4] == [n - 13, n + 13, -13 * n, n % -13]
        assert list(map(int, lines[1:])) == [round(n, -2), 0, 4*n + 6, -(2**53)]


def test_exact_js_json_records(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """record Invoice { number: Int, note: Option[Text] }
let packet = read_input()
let invoice: Invoice = read_json(packet)
let raw = read_json(packet)
print write_typed_json(invoice)
print write_json(raw)
print write_typed_json(invoice with {number: 9007199254740993})
""")
    data = {"number": 2**193 + 1, "note": 'Ω, "1": 123'}
    with_note = compare(frontends, node, src, output, json.dumps(data))
    assert list(map(json.loads, with_note.splitlines())) == [data, data, dict(data, number=2**53 + 1)]
    for bad in ['{"number":false}', '{"number":5.5}', r'{"number":1,"note":"\ud800"}']:
        compare(frontends, node, src, output, bad, valid=False)


def test_exact_js_is_explicit_and_never_partially_published(tmp_path, frontends):
    src, dest = tmp_path / "app.bee", tmp_path / "app.cjs"
    dest.write_bytes(b"untouched")
    for edition, text in [("0.38", "print 1"), (PREVIEW, 'let i: Int = "wrong"'),
                          (PREVIEW, 'use py:json as data\nprint data.dumps(7)')]:
        src.write_text(text + "\n")
        run = invoke(frontends[0], src, "build", edition, "--target", "js-exact", "-o", dest)
        assert run.returncode != 0 and dest.read_bytes() == b"untouched", run
    src.write_text("print 9007199254740993\n")
    checked = invoke(frontends[0], src, "build", PREVIEW, "--target", "js", "-o", dest)
    assert checked.returncode and "exact range" in checked.stderr and dest.read_bytes() == b"untouched"


def test_exact_js_rounds_once_when_crossing_float_boundary(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """record Bill { number: Int, fee: Option[Float] }
fn ratio(n: Int, d: Int) -> Float = n / d
fn rounded(n: Float, d: Int) -> Float = round_number(n, d)
let bill = Bill(number: as_integer(read_input()), fee: 7)
print bill.fee ?? 0.0
print ratio(bill.number, bill.number * 3)
print ratio(1, bill.number)
print rounded(2.675, 2)
print rounded(-0.25, -1000000000000000000000)
""")
    for value in (2**53 + 1, -(2**130), 2**1074, -(10**400)):
        lines = compare(frontends, node, src, output, str(value)).splitlines()
        assert lines == ["7.0", str(1 / 3), str(1 / value), "2.67", "-0.0"]


def test_exact_js_keeps_integer_and_float_json_tokens_distinct(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """let raw = read_json(read_input())
print write_json(raw)
""")
    raw = '[9007199254740993,1.0,1e-07,-0.0,"9007199254740993"]'
    assert compare(frontends, node, src, output, raw) == raw + "\n"


def test_exact_js_enum_boundaries_validate_integer_payloads(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """enum Value { Missing, Paid(Int) }
let amount: Value = read_json(read_input())
print write_typed_json(amount)
""")
    data = {"__tag": "Paid", "__args": [2**110 + 1]}
    assert json.loads(compare(frontends, node, src, output, json.dumps(data))) == data
    for bad in [dict(data, __tag="Unknown"), dict(data, __args=[]), dict(data, __args=[True]),
                dict(data, __args=[{"__tag": "Paid", "__args": [123]}])]:
        compare(frontends, node, src, output, json.dumps(bad), valid=False)


def test_tagged_object_cannot_pose_as_scalar_in_preview_exports(tmp_path, frontends, node):
    import sys

    src = tmp_path / "enum.bee"
    src.write_text("""enum Payment { Paid(Int) }
let amount: Payment = read_json(read_input())
print write_typed_json(amount)
""")
    for target, runtime in (("js", node), ("js-exact", node), ("py", sys.executable)):
        output = tmp_path / ("export.py" if target == "py" else "export.cjs")
        result = invoke(frontends[0], src, "build", PREVIEW, "--target", target, "-o", output)
        assert not result.returncode, result
        data = {"__tag": "Paid", "__args": [7]}
        for value in (data, dict(data, __args=[data])):
            run = subprocess.run([runtime, output], input=json.dumps(value), text=True,
                                 timeout=30, capture_output=True)
            if value == data:
                assert not run.returncode and json.loads(run.stdout) == data, run
            else:
                assert run.returncode and not run.stdout, run


def test_preview_colors_across_backends(tmp_path, frontends, node):
    import sys

    def exercise(program, examples):
        src = tmp_path / "colors.bee"
        src.write_text(program, encoding="utf-8")
        commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
        for target, runtime in (("js", node), ("js-exact", node), ("py", sys.executable)):
            out = tmp_path / (target + (".py" if target == "py" else ".cjs"))
            result = invoke(frontends[0], src, "build", PREVIEW, "--target", target, "-o", out)
            assert not result.returncode, result
            commands.append([runtime, out])
        for command in commands:
            for data, expected in examples:
                run = subprocess.run(command, input=data, text=True, capture_output=True, timeout=30)
                if expected is None:
                    assert run.returncode and not run.stdout, run
                else:
                    assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run

    exercise("""fn paint(n: Int) -> Color = mix_rgb(n, 60, 170)
print mix_rgb(255, 0, 0)
print paint(9)
print hex_color("#Def")
print color_contrast(paint(3), hex_color("#F00"))
print color_contrast(hex_color("#000"), hex_color("#fff"))
""", [("", "#ff0000\n#093caa\n#ddeeff\n2.354448323162065\n21.0\n")])
    exercise("print mix_rgb(0, as_integer(read_input()), 255)\n", [
        ("0", "#0000ff\n"), ("255", "#00ffff\n"),
        ("256", None), ("-1", None), (str(2**90), None)])
    exercise("""let palette: List[Color] = read_json(read_input())
print write_typed_json(palette)
""", [('["#aBC", "#AB0909"]', '["#aabbcc", "#ab0909"]\n'),
      ('["#fff "]', None), ('["#zzzzzz"]', None), ("[0]", None),
      ('[{"__tag": "Color", "__args": []}]', None)])


def test_preview_invalid_color_literals(tmp_path, frontends):
    path = tmp_path / "wrong.bee"
    for program in ('print mix_rgb(0, 256, 1)', 'print mix_rgb(0, true, 1)',
                    'print hex_color("fff")', 'print color_contrast("#000", "#fff")'):
        path.write_text(program + "\n", encoding="utf-8")
        for cli in frontends:
            result = invoke(cli, path, "check")
            assert result.returncode and "E_" in result.stderr, result


def test_exact_js_selected_values_keep_their_numeric_kind(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """let x = keep_between(as_integer(next_line()), -10, 10.0)
let values = [x, x]
let none_left: List[Float] = []
let report = summarize value in values {
    n: count
    amount: sum value
}
print write_typed_json(report)
print total(values)
print total(none_left)
print total([x, 0.5])
print x + x
print x - x
print x * x
print x % 2
print x / x
print round_number(x, -1)
print magnitude(x)
print round_down(x)
print round_to_even(x)
print round_from_zero(x)
print as_integer(x)
print next_line()
""")
    for value, selected in ((-12, -10), (3, 3), (12, 10.0)):
        expected = ['{"n": 2, "amount": ' + str(2.0 * selected) + '}', 2 * selected, 0,
                    selected + 0.5, 2 * selected, selected - selected, selected**2,
                    selected % 2, 1.0, round(selected, -1), abs(selected), *([int(selected)] * 4), "end"]
        assert compare(frontends, node, src, output, f"{value}\nend\n").splitlines() == list(map(str, expected))


def test_exact_js_selected_wide_int_is_not_converted_to_double(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """let x = keep_between(as_integer(read_input()), -1.0, 1000000000000000000000)
print x + 1
print x * 2
print x % 7
print round_to_even(x)
print round_number(x, -1)
print total([x, x])
""")
    x = 2**64 + 317
    assert compare(frontends, node, src, output, str(x)).splitlines() == list(map(str, (
        x + 1, x * 2, x % 7, x, round(x, -1), x * 2)))


def test_exact_js_float_reducer_normalizes_each_mixed_term(tmp_path, frontends, node):
    src, output = build(frontends, tmp_path, """let rows: List[Int] = read_json(read_input())
let result = summarize x in rows {
    selected: sum keep_between(x, 0, 3.0)
    original: sum x
}
print write_typed_json(result)
""")
    for rows, selected in (([], 0.0), ([1, 2], 3.0), ([-10, 2, 4], 5.0), ([2**60, 2], 5.0)):
        expected = json.dumps({"selected": selected, "original": sum(rows)}) + "\n"
        assert compare(frontends, node, src, output, json.dumps(rows)) == expected
