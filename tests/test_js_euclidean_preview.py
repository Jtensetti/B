"""Preview Euclidean division gives the right answer for safe JS operands."""
import shutil
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


CASES = [
    (-9007199254740991, 4503599627370495),
    (-9007199254740991, -4503599627370495),
    (-9007199254740990, 3002399751580331),
    (9007199254740991, -4503599627370495),
    (-17, -5), (-17, 5), (17, -5), (17, 5), (0, -5), (-20, 5),
]
FUNCTIONS = """fn q(a: Int, b: Int) -> Int = divide_euclidean(a, b)
fn r(a: Int, b: Int) -> Int = euclidean_leftover(a, b)
fn s(a: Int, b: Int) -> Int = signed_leftover(a, b)
"""


def expected_values(a, b):
    r = a % abs(b)
    q = (a - r) // b
    signed = -(abs(a) % abs(b)) if a < 0 else a % abs(b)
    return [str(x) for x in (q, r, signed)]


def test_preview_euclidean_js_matches_host_native_and_hive(tmp_path, frontends):
    source = tmp_path / "balances.bee"
    source.write_text(FUNCTIONS + "".join(f"print {f}({a}, {b})\n" for a, b in CASES for f in "qrs"),
                      encoding="utf-8")
    expected = [x for a, b in CASES for x in expected_values(a, b)]
    for command in frontends:
        result = invoke(command, source, "run")
        assert result.returncode == 0 and not result.stderr and result.stdout.splitlines() == expected, result
    node = shutil.which("node")
    if node:
        artifact = tmp_path / "balances.cjs"
        result = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", artifact)
        assert result.returncode == 0, result
        replay = subprocess.run([node, artifact], capture_output=True, encoding="utf-8", timeout=30)
        assert replay.returncode == 0 and not replay.stderr and replay.stdout.splitlines() == expected, replay
        old = tmp_path / "historical.cjs"
        result = invoke(frontends[0], source, "build", "0.38", "--target", "js", "-o", old)
        assert result.returncode == 0, result
        frozen = subprocess.run([node, old], capture_output=True, encoding="utf-8", timeout=30)
        assert frozen.returncode == 0 and frozen.stdout.splitlines()[1] == "4503599627370493", frozen
    hive = tmp_path / "balances.hive"
    result = invoke(frontends[0], source, "build", PREVIEW, "--target", "hive", "-o", hive)
    assert result.returncode == 0, result
    source.unlink()
    replay = subprocess.run([*frontends[1], "run", hive], capture_output=True, encoding="utf-8", timeout=30)
    assert replay.returncode == 0 and not replay.stderr and replay.stdout.splitlines() == expected, replay


def test_preview_web_euclidean_uses_exact_intermediates(tmp_path, frontends):
    node = shutil.which("node")
    if node is None:
        import pytest
        pytest.skip("requires Node to exercise the generated script")
    source = tmp_path / "balances_web.bee"
    source.write_text(
        FUNCTIONS + 'fn jury(a: Int, b: Int) -> Text = if r(a, b) == 4503599627370494 '
        'and q(a, b) == -3 and s(-20, 5) == 0 then "correct" else "different"\n'
        'view app() = page(title: "Balances", [metric("Value", jury(-9007199254740991, 4503599627370495))])\n',
        encoding="utf-8",
    )
    artifact = tmp_path / "balances.html"
    result = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", artifact)
    assert result.returncode == 0, result
    script = artifact.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner = tmp_path / "run.cjs"
    runner.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}\n"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8",
    )
    replay = subprocess.run([node, runner], capture_output=True, encoding="utf-8", timeout=30)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, "correct\n", ""), replay
