"""Float remainder and conversions must preserve sign, precision and Bee spelling."""
import subprocess
import sys

from test_js_integer_arithmetic_preview import node
from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_remainder_and_spelling(tmp_path, frontends, node):
    src = tmp_path / "remainder.bee"
    src.write_text("""fn residue(x: Float, y: Float) -> Float = x % y
let a = as_decimal(next_line())
let missing = read_json(next_line())
let n = as_integer(read_input())
let widened: Float = n
print a % 100000000000000000000.0
print residue(a, -100000000000000000000.0)
print residue(-a, 100000000000000000000.0)
print residue(-a, -100000000000000000000.0)
print spell_value(residue(a, -1.0))
print spell(residue(-a, 1.0))
print spell_value(missing)
print spell(missing)
print spell([a, -0.0, 0.00001])
print spell_value(true)
print spell(false)
print spell_value("as is")
print spell_value(n)
print spell(widened)
print spell_value(keep_between(n, 1, 10.0))
""")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target, runtime in (("py", sys.executable), ("js-exact", node)):
        artifact = tmp_path / (target + (".py" if target == "py" else ".cjs"))
        result = invoke(frontends[0], src, "build", PREVIEW, "--target", target, "-o", artifact)
        assert not result.returncode, result
        commands.append([runtime, artifact])
    prefix = ("1.0\n-1e+20\n1e+20\n-1.0\n-0.0\n0.0\nNone\nnone\n"
              "[1.0, -0.0, 1e-05]\ntrue\nfalse\nas is\n")
    for number in (7, 2**53 + 1):
        for command in commands:
            result = subprocess.run(command, input=f"1.0\nnull\n{number}", text=True,
                                    capture_output=True, timeout=30)
            expected = prefix + f"{number}\n{float(number)}\n{min(number, 10.0)}\n"
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_preview_js_float_remainder(tmp_path, frontends, node):
    src, artifact = tmp_path / "float.bee", tmp_path / "float.cjs"
    src.write_text("""let a = as_decimal(read_input())
print a % 100000000000000000000.0
print a % -100000000000000000000.0
print a % -1.0
print -a % 1.0
""")
    result = invoke(frontends[0], src, "build", PREVIEW, "--target", "js", "-o", artifact)
    assert not result.returncode, result
    assert subprocess.check_output([node, artifact], input="1.0", text=True, timeout=30) == (
        "1.0\n-1e+20\n-0.0\n0.0\n")


def test_preview_float_remainder_web_and_archived_js(tmp_path, frontends, node):
    src, html = tmp_path / "remainder.bee", tmp_path / "remainder.html"
    label = "fn label(a: Float) -> Text = show_decimals(a % 100000000000000000000.0, 1)\n"
    src.write_text(label + 'view app() = page(title: "Remainder", [metric("Value", label(1.0))])\n')
    result = invoke(frontends[0], src, "build", PREVIEW, "--target", "web", "-o", html)
    assert not result.returncode, result
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner = tmp_path / "run.cjs"
    runner.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}\n"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8")
    assert subprocess.check_output([node, runner], text=True, timeout=30) == "1.0\n"
    src.write_text(label + "print label(1.0)\nprint spell_value(-0.0)\n")
    result = invoke(frontends[0], src, "build", "0.38", "--target", "js", "-o", runner)
    assert not result.returncode, result
    assert subprocess.check_output([node, runner], text=True, timeout=30) == "0.0\n0\n"
