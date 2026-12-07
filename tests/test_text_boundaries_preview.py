"""Empty delimiters preserve Unicode scalar boundaries on all Preview targets."""
import json
import os
import shutil
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_text_boundary_parity(tmp_path, frontends):
    reference, engine = frontends
    node = shutil.which("node")
    source = tmp_path / "texts.bee"
    js = tmp_path / "texts.cjs"
    hive = tmp_path / "texts.hive"
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for valid in (True, False):
        if valid:
            source.write_text(
                'print write_typed_json(swap_text("🐝é", "", "/"))\n'
                'print write_typed_json(swap_text("", "", "/"))\n'
                'print write_typed_json(swap_text("🐝", "", ""))\n'
                'print write_typed_json(swap_text("a🐝b🐝", "🐝", "$&"))\n'
                'print write_typed_json(cut_text("🐝/é/", "/"))\n',
                encoding="utf-8",
            )
        else:
            source.write_text(
                'fn words(value: Text, sep: Text) -> List[Text] = cut_text(value, sep)\n'
                'print write_typed_json(words("🐝é", ""))\n', encoding="utf-8")
        cases = [invoke(command, source, "run") for command in frontends]
        artifact = hive.with_name(f"texts-{valid}.hive")
        built = invoke(reference, source, "build", PREVIEW, "--target", "hive", "-o", artifact)
        assert built.returncode == 0, built
        if node:
            built = invoke(reference, source, "build", PREVIEW, "--target", "js", "-o", js)
            assert built.returncode == 0, built
            cases.append(subprocess.run([node, js], capture_output=True, text=True, timeout=30))
        source.unlink()
        cases.append(subprocess.run([*engine, "run", artifact], env=clean,
                                    capture_output=True, text=True, timeout=30))
        for result in cases:
            if valid:
                assert result.returncode == 0 and not result.stderr, result
                assert [json.loads(line) for line in result.stdout.splitlines()] == [
                    "/🐝/é/", "/", "🐝", "a$&b$&", ["🐝", "é", ""]]
            else:
                assert result.returncode != 0 and not result.stdout, result
                assert "E_VALUE: empty separator" in result.stderr, result

    if node:
        # The historical JS target keeps its old, code-unit semantics.
        source.write_text('print write_typed_json(swap_text("🐝", "", "/"))\n', encoding="utf-8")
        old = tmp_path / "historical.cjs"
        built = invoke(reference, source, "build", "0.38", "--target", "js", "-o", old)
        assert built.returncode == 0, built
        result = subprocess.run([node, old], capture_output=True, text=True, timeout=30)
        assert result.returncode == 0 and json.loads(result.stdout) == "\ud83d/\udc1d", result


def test_preview_web_text_boundaries(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        return
    src = tmp_path / "web.bee"
    src.write_text(
        'fn label(value: Text) -> Text = swap_text(value, "", "/")\n'
        'view app() = page(title: "Text", [metric("Value", label("🐝é"))])\n', encoding="utf-8")
    page = tmp_path / "page.html"
    built = invoke(frontends[0], src, "build", PREVIEW, "--target", "web", "-o", page)
    assert built.returncode == 0, built
    script = page.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    runner = tmp_path / "page.cjs"
    runner.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}\n"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8")
    result = subprocess.run([node, runner], capture_output=True, encoding="utf-8", timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, "/🐝/é/\n", ""), result
