"""Preview JS arithmetic preserves safe Int results and rejects rounding."""
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


MAX = 9007199254740991
VALUES = [0, 1, -1, MAX - 1, -(MAX - 1), MAX, -MAX, MAX // 2, -(MAX // 2)]
FUNCTION = "fn remainder(a: Int, b: Int) -> Int = a % b\n"


def run_node(node, path):
    return subprocess.run([node, path], capture_output=True, text=True, timeout=30)


@pytest.fixture
def node():
    path = shutil.which("node")
    if path is None:
        pytest.skip("Node exercises generated JS")
    return path


def test_preview_int_remainder_matches_host_standalone_and_hive(tmp_path, frontends, node):
    source = tmp_path / "remainder.bee"
    cases = [(a, b) for a in VALUES for b in VALUES if b]
    source.write_text(FUNCTION + "".join(f"print remainder({a}, {b})\n" for a, b in cases), encoding="utf-8")
    expected = [str(a % b) for a, b in cases]
    for compiler in frontends:
        result = invoke(compiler, source, "run")
        assert result.returncode == 0 and not result.stderr and result.stdout.splitlines() == expected, result
    js, legacy, hive = (tmp_path / name for name in ("safe.cjs", "old.cjs", "safe.hive"))
    for edition, target, artifact in [(PREVIEW, "js", js), ("0.38", "js", legacy), (PREVIEW, "hive", hive)]:
        result = invoke(frontends[0], source, "build", edition, "--target", target, "-o", artifact)
        assert result.returncode == 0, result
    old = run_node(node, legacy)
    i = cases.index((MAX - 1, MAX))
    assert old.returncode == 0 and old.stdout.splitlines()[i] == str(MAX - 2), old
    source.unlink()
    for result in (run_node(node, js), subprocess.run([*frontends[1], "run", hive], capture_output=True, text=True, timeout=30)):
        assert result.returncode == 0 and not result.stderr and result.stdout.splitlines() == expected, result


@pytest.mark.parametrize(("op", "right", "native"), [("+", 2, MAX + 2), ("-", -2, MAX + 2), ("*", 3, MAX * 3)])
def test_preview_js_refuses_a_rounded_integer_result(tmp_path, frontends, node, op, right, native):
    source = tmp_path / "int_result.bee"
    source.write_text(f"fn apply(a: Int, b: Int) -> Int = a {op} b\nprint apply({MAX}, {right})\n", encoding="utf-8")
    for compiler in frontends:
        exact = invoke(compiler, source, "run")
        assert (exact.returncode, exact.stderr, exact.stdout) == (0, "", f"{native}\n"), exact
    artifact = tmp_path / "range.cjs"
    result = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", artifact)
    assert result.returncode == 0, result
    result = run_node(node, artifact)
    assert result.returncode and not result.stdout and "Int outside JavaScript exact range" in result.stderr, result


@pytest.mark.parametrize("overflow", [False, True])
def test_preview_web_does_not_render_a_rounded_int(tmp_path, frontends, node, overflow):
    source, artifact = tmp_path / "value.bee", tmp_path / "value.html"
    fn = "fn value(a: Int) -> Text = spell_value(a + 2)\n" if overflow else (
        f'fn value() -> Text = if remainder({MAX - 1}, {MAX}) == {MAX - 1} '
        'and (3 + 5) * 7 - 1 == 55 and "a" + "b" == "ab" then "exact" else "wrong"\n'
    )
    call = f"value({MAX})" if overflow else "value()"
    source.write_text(FUNCTION + fn + f'view app() = page(title: "Counters", [metric("Value", {call})])\n',
                      encoding="utf-8")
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
    result = run_node(node, runner)
    if overflow:
        assert result.returncode and not result.stdout and "Int outside JavaScript exact range" in result.stderr, result
    else:
        assert (result.returncode, result.stdout, result.stderr) == (0, "exact\n", ""), result
