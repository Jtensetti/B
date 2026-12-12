"""Web/JS numeric conversions must either emit an exact Int or refuse it."""
import os
import subprocess

import pytest

from test_js_integer_arithmetic_preview import node, run_node
from test_rounding_preview import PREVIEW, frontends, invoke


CONVERSIONS = (
    "round_up", "round_down", "as_integer", "round_number", "round_to_even", "round_from_zero",
)


def test_preview_conversions_match_for_in_range_results(tmp_path, frontends, node):
    source, output = tmp_path / "conversions.bee", tmp_path / "conversions.cjs"
    setup = ''.join(f'fn test_{i}(x: Float) -> Int = {word}(x)\n'
                    for i, word in enumerate(CONVERSIONS))
    calls = ''.join(f'print test_{i}({x})\n' for x in ("-1.25", "-0.25", "0.5", "9007199254740991.0")
                    for i in range(len(CONVERSIONS)))
    source.write_text(setup + calls, encoding="utf-8")
    oracle = [-1, -2, -1, -1, -1, -1, 0, -1, 0, 0, 0, 0,
              1, 0, 0, 0, 0, 1, *([9007199254740991] * 6)]
    expected = ''.join(f"{value}\n" for value in oracle)
    for cmd in frontends:
        run = invoke(cmd, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", output)
    assert built.returncode == 0, built
    run = run_node(node, output)
    assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run


@pytest.mark.parametrize("word", CONVERSIONS)
def test_preview_js_refuses_conversions_outside_exact_range(tmp_path, frontends, node, word):
    source, output = tmp_path / "conversion.bee", tmp_path / "conversion.cjs"
    source.write_text(f"fn convert_it(x: Float) -> Int = {word}(x)\n"
                      "print convert_it(9007199254740992.0)\n", encoding="utf-8")
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", output)
    assert built.returncode == 0, built
    run = run_node(node, output)
    assert run.returncode and not run.stdout and "Int outside JavaScript exact range" in run.stderr, run


def test_preview_wide_integer_remains_native_and_no_web_value_is_rendered(tmp_path, frontends, node):
    source = tmp_path / "conversion.bee"
    hive, frozen = tmp_path / "conversion.hive", tmp_path / "old.cjs"
    source.write_text("fn convert_it(x: Float) -> Int = round_down(x)\n"
                      "print convert_it(-9007199254740992.0)\n", encoding="utf-8")
    for edition, target, artifact in [(PREVIEW, "hive", hive), ("0.38", "js", frozen)]:
        built = invoke(frontends[0], source, "build", edition, "--target", target, "-o", artifact)
        assert built.returncode == 0, built
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver["SystemRoot"] = os.environ["SystemRoot"]
    native = subprocess.run([*frontends[1], "run", hive], cwd=tmp_path, env=receiver,
                            capture_output=True, text=True, timeout=30)
    assert (native.returncode, native.stdout, native.stderr) == (0, "-9007199254740992\n", ""), native
    old = run_node(node, frozen)
    assert old.returncode and not old.stdout and "Expected Int at B boundary" in old.stderr, old
    source.write_text('fn label(x: Float) -> Text = spell_value(round_down(x))\n'
                      'view app() = page(title: "Capacity", [metric("Value", label(-9007199254740992.0))])\n',
                      encoding="utf-8")
    html = tmp_path / "app.html"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", html)
    assert built.returncode == 0, built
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
    browser = run_node(node, runner)
    assert browser.returncode and not browser.stdout and "Int outside JavaScript exact range" in browser.stderr, browser


def test_round_from_zero_preview_uses_the_original_float_once(tmp_path, frontends, node):
    source = tmp_path / "rounding.bee"
    source.write_text(
        "fn away(x: Float) -> Int = round_from_zero(x)\n"
        "print away(0.49999999999999994)\n"
        "print away(-0.49999999999999994)\n"
        "print away(0.5)\n"
        "print away(-0.5)\n",
        encoding="utf-8",
    )
    expected = "0\n0\n1\n-1\n"
    old = "1\n-1\n1\n-1\n"
    for cmd in frontends:
        run = invoke(cmd, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
        previous = invoke(cmd, source, "run", "0.38")
        assert (previous.returncode, previous.stdout, previous.stderr) == (0, old, ""), previous
    targets = {"js": tmp_path / "out.cjs", "py": tmp_path / "out.py", "hive": tmp_path / "out.hive"}
    for kind, artifact in targets.items():
        result = invoke(frontends[0], source, "build", PREVIEW, "--target", kind, "-o", artifact)
        assert result.returncode == 0, result
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver["SystemRoot"] = os.environ["SystemRoot"]
    for result in (
        run_node(node, targets["js"]),
        subprocess.run([frontends[0][0], targets["py"]], capture_output=True, text=True, timeout=30),
        subprocess.run([*frontends[1], "run", targets["hive"]], cwd=tmp_path, env=receiver,
                       capture_output=True, text=True, timeout=30),
    ):
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_preview_round_to_even_preserves_wide_integers_and_replays_older_comb(tmp_path, frontends, node):
    from pathlib import Path

    source = tmp_path / "rounding.bee"
    source.write_text("""fn identity(x: Int) -> Int = round_to_even(x)
print identity(9007199254740993)
print round_to_even(-9007199254740993)
print round_to_even(2.5)
print round_to_even(-3.5)
""")
    current = "9007199254740993\n-9007199254740993\n2\n-4\n"
    old = "9007199254740992\n-9007199254740992\n2\n-4\n"
    engine = frontends[1]
    # The fixture was compiled with the preceding Preview round_even instruction.
    previous = Path(__file__).with_name("native_fixtures") / "round_even_legacy_preview.comb"
    assert subprocess.check_output([*engine, previous], text=True, timeout=30) == old
    commands = []
    for i, command in enumerate(frontends):
        for edition, expected in (("0.38", old), (PREVIEW, current)):
            result = invoke(command, source, "run", edition)
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        archive = tmp_path / f"rounded-{i}.hive"
        built = invoke(command, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert not built.returncode, built
        commands.append([*engine, "run", archive])
    for target, runtime in (("js-exact", node), ("py", frontends[0][0])):
        path = tmp_path / f"rounded.{target}"
        built = invoke(frontends[0], source, "build", PREVIEW, "--target", target, "-o", path)
        assert not built.returncode, built
        commands.append([runtime, path])
    source.unlink()
    for command in commands:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, current, ""), result
