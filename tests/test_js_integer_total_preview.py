"""Typed sums in JS/Web must not round an intermediate ledger balance."""
import subprocess

from test_js_integer_arithmetic_preview import MAX, node, run_node
from test_rounding_preview import PREVIEW, frontends, invoke


FUNCTION = "fn balance(items: List[Int]) -> Int = total(items)\n"
FORWARD = f"[{MAX}, 2, {-MAX}]"
BACKWARD = f"[{-MAX}, -2, {MAX}]"


def test_preview_preserves_integer_totals_after_a_reversal(tmp_path, frontends, node):
    source = tmp_path / "ledger.bee"
    source.write_text(
        FUNCTION
        + 'fn ratio(items: List[Float]) -> Float = total(items)\n'
        + f'print balance({FORWARD})\n'
        + f'print balance({BACKWARD})\n'
        + f'print balance([{MAX}, {MAX}, {MAX}, {-MAX}, 7, {-MAX}, {-MAX}])\n'
        + 'let empty: List[Int] = []\nprint balance(empty)\n'
        + 'print ratio([0.75, 0.5, -0.25]) == 1.0\n',
        encoding="utf-8",
    )
    expected = "2\n-2\n7\n0\nTrue\n"
    for cmd in frontends:
        result = invoke(cmd, source, "run")
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
    current, frozen, hive = (tmp_path / f for f in ("current.cjs", "frozen.cjs", "current.hive"))
    for edition, target, artifact in [(PREVIEW, "js", current), ("0.38", "js", frozen), (PREVIEW, "hive", hive)]:
        result = invoke(frontends[0], source, "build", edition, "--target", target, "-o", artifact)
        assert result.returncode == 0, result
    previous = run_node(node, frozen)
    assert previous.returncode == 0 and previous.stdout.startswith("1\n-1\n"), previous
    source.unlink()
    for result in (run_node(node, current), subprocess.run([*frontends[1], "run", hive],
                   capture_output=True, text=True, timeout=30)):
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_preview_js_does_not_print_out_of_range_total(tmp_path, frontends, node):
    source, artifact = tmp_path / "ledger.bee", tmp_path / "ledger.cjs"
    source.write_text(FUNCTION + f"print balance([{MAX}, 2])\n", encoding="utf-8")
    for cmd in frontends:
        result = invoke(cmd, source, "run")
        assert (result.returncode, result.stdout, result.stderr) == (0, f"{MAX + 2}\n", ""), result
    result = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", artifact)
    assert result.returncode == 0, result
    result = run_node(node, artifact)
    assert result.returncode and not result.stdout and "Int outside JavaScript exact range" in result.stderr, result


def test_preview_web_renders_the_exact_total(tmp_path, frontends, node):
    source, html = tmp_path / "ledger.bee", tmp_path / "ledger.html"
    source.write_text(FUNCTION + 'fn label(values: List[Int]) -> Text = spell_value(balance(values))\n'
                      + f'view app() = page(title: "Capacity", [metric("Net", label({FORWARD}))])\n',
                      encoding="utf-8")
    result = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", html)
    assert result.returncode == 0, result
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner = tmp_path / "render.cjs"
    runner.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}\n"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8",
    )
    result = run_node(node, runner)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\n", ""), result
