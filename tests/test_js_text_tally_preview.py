"""Text tally counts Unicode scalars across Preview launch paths."""
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


TEXTS = ("", "abc", "e\u0301", "🐝", "a🐝🐝z", "👨‍👩‍👧‍👦", "水\uE000𞤀", "🐝abc🐝")


def test_preview_js_tally_matches_host_and_native(tmp_path, frontends):
    source = tmp_path / "counts.bee"
    source.write_text("fn chars(v: Text) -> Int = tally(v)\n" + "".join(f'print chars("{v}")\n' for v in TEXTS),
                      encoding="utf-8")
    expected = [str(len(v)) for v in TEXTS]
    for frontend in frontends:
        observed = invoke(frontend, source, "run")
        assert observed.returncode == 0 and observed.stdout.splitlines() == expected, observed
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node to exercise generated JS")
    for edition in (PREVIEW, "0.38"):
        target = tmp_path / f"{edition}.cjs"
        compiled = invoke(frontends[0], source, "build", edition, "--target", "js", "-o", target)
        assert compiled.returncode == 0, compiled
        script = target.read_text(encoding="utf-8")
        assert ("return Array.from(x).length;" in script) == (edition == "0.38")
        replay = subprocess.run([node, target], capture_output=True, encoding="utf-8", timeout=30)
        assert replay.returncode == 0 and not replay.stderr and replay.stdout.splitlines() == expected, replay


def test_preview_web_tally_preserves_unicode_scalars(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node to exercise generated Web script")
    source = tmp_path / "counts_web.bee"
    source.write_text(
        'fn label(text: Text) -> Text = if tally(text) == 10 then "correct" else "different"\n'
        'view app() = page(title: "Counts", [metric("Value", label("a🐝👨‍👩‍👧‍👦水"))])\n',
        encoding="utf-8",
    )
    artifact = tmp_path / "counts.html"
    compiled = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", artifact)
    assert compiled.returncode == 0, compiled
    script = artifact.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    assert "return Array.from(x).length;" not in script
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
