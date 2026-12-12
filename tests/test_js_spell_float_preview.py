"""Finite Floats keep their Bee spelling when compiled to JS or Web."""
import os
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_spell_float_matches_standalone_js_and_offline_hive(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    src = tmp_path / "spell.bee"
    src.write_text(
        "let reading: Float = read_json(read_input())\n"
        "print spell(reading)\nprint spell(5.0)\nprint spell(5)\n"
        "print spell(-0.0)\nprint spell(0.0000001)\nprint spell(0.00001)\n"
        "print spell(10000000000000000.0)\n",
        encoding="utf-8",
    )
    js, frozen, hive = tmp_path / "spell.cjs", tmp_path / "frozen.cjs", tmp_path / "spell.hive"
    for edition, target, out in ((PREVIEW, "js", js), ("0.38", "js", frozen), (PREVIEW, "hive", hive)):
        built = invoke(frontends[0], src, "build", edition, "--target", target, "-o", out)
        assert not built.returncode, built
    normal = b"5.0\n5\n-0.0\n1e-07\n1e-05\n1e+16\n"
    cases = [(b"35.0", b"35.0\n"), (b"-0.0", b"-0.0\n"), (b"0.0001", b"0.0001\n")]
    def check(cmd, data, expected, env=None):
        r = subprocess.run(cmd, input=data, capture_output=True, timeout=30, env=env)
        assert (r.returncode, r.stdout, r.stderr) == (0, expected, b""), r
    for data, first in cases:
        for cmd in [*[subprocess_cmd + ["run", src, "--edition", PREVIEW] for subprocess_cmd in frontends],
                    [node, js]]:
            check(cmd, data, first + normal)
    check([node, frozen], b"35.0", b"35\n5\n5\n0\n1e-7\n0.00001\n10000000000000000\n")
    src.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        for key in ("SystemRoot", "USERPROFILE", "TMP", "TEMP"):
            if key in os.environ:
                receiver[key] = os.environ[key]
    for data, first in cases:
        check([*frontends[1], "run", hive], data, first + normal, receiver)


def test_preview_web_metric_spells_float_consistently(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to execute the generated Web script")
    src, html, script = [tmp_path / name for name in ("spell.bee", "view.html", "view.cjs")]
    src.write_text('view app() = page(title: "Reading", [metric("Value", spell(-0.0))])\n', encoding="utf-8")
    built = invoke(frontends[0], src, "build", PREVIEW, "--target", "web", "-o", html)
    assert not built.returncode, built
    content = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    script.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + content + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8",
    )
    result = subprocess.run([node, script], capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"-0.0\n", b""), result


def test_float_spelling_distinguishes_the_selected_numeric_operand(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    src = tmp_path / "numbers.bee"
    src.write_text(
        "fn label(n: Float) -> Text = spell_value(n)\n"
        "let k = as_integer(next_line())\n"
        "print spell_value(keep_between(k, 1, 10.0))\n"
        "print spell(keep_between(k, 1.0, 10))\n"
        "print label(as_decimal(next_line()))\n"
        "print spell_value(as_decimal(next_line()))\n"
        "print next_line()\n", encoding="utf-8")
    commands = [[*cmd, "run", src, "--edition", PREVIEW] for cmd in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / f"{target}.cjs"
        assert not invoke(frontends[0], src, "build", PREVIEW, "--target", target, "-o", dest).returncode
        commands.append([node, dest])
    for n, low, high in ((0, "1", "1.0"), (3, "3", "3"), (20, "10.0", "10")):
        for command in commands:
            result = subprocess.run(command, input=f"{n}\n-0.0\n1.0\nend\n", text=True,
                                    capture_output=True, timeout=30)
            assert (result.returncode, result.stdout, result.stderr) == (
                0, f"{low}\n{high}\n-0.0\n1.0\nend\n", ""), result


def test_mixed_selection_type_follows_aliases_without_leaking_into_local_names(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    src = tmp_path / "aliases.bee"
    src.write_text("""let k = as_integer(next_line())
let v = keep_between(k, 1, 10.0)
let w = v
print spell(w)
print spell_value(v)
print w
print let v: Float = 2.0 in spell(v)
print keep_between(w, 1, 10.0)
""", encoding="utf-8")
    commands = [[*cmd, "run", src, "--edition", PREVIEW] for cmd in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / f"{target}.cjs"
        assert not invoke(frontends[0], src, "build", PREVIEW, "--target", target, "-o", dest).returncode
        commands.append([node, dest])
    for n, value in ((3, "3"), (12, "10.0")):
        for command in commands:
            result = subprocess.run(command, input=str(n), text=True, capture_output=True, timeout=30)
            assert (result.returncode, result.stdout, result.stderr) == (
                0, f"{value}\n{value}\n{value}\n2.0\n{value}\n", ""), result


def test_nested_clamps_do_not_duplicate_reads(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    src = tmp_path / "nested.bee"
    src.write_text("""print spell(keep_between(keep_between(3, 1, 10.0), 1, 20.0))
let value = keep_between(keep_between(as_integer(next_line()), 1, 10.0), 1, 20.0)
print spell(value)
print spell_value(keep_between(12, 1, keep_between(as_integer(next_line()), 3, 10.0)))
print next_line()
""", encoding="utf-8")
    commands = [[*cmd, "run", src, "--edition", PREVIEW] for cmd in frontends]
    for target in ("js", "js-exact"):
        dest = tmp_path / f"{target}.cjs"
        assert not invoke(frontends[0], src, "build", PREVIEW, "--target", target, "-o", dest).returncode
        commands.append([node, dest])
    for n, value in ((4, "4"), (22, "10.0")):
        for cmd in commands:
            r = subprocess.run(cmd, input=f"{n}\n{n}\nlast\n", text=True, capture_output=True, timeout=30)
            assert (r.returncode, r.stdout, r.stderr) == (0, f"3\n{value}\n{value}\nlast\n", ""), r


def test_web_preserves_static_and_reactive_clamp_choices(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    src, html, script = [tmp_path / name for name in ("clamp.bee", "view.html", "view.cjs")]
    src.write_text("""let v = keep_between(3, 1, 10.0)
state { n: Int = 3 }
action raise_value() { n = n + 4 }
let bounded = keep_between(n, 1, 10.0)
let selected = bounded
let local_label = let selected = keep_between(n, 1, 10.0) in write_typed_json(selected)
view app() = page(title: "Reading", [metric("Value", spell(v) + "/" + spell_value(selected) + "/" + local_label)])
""", encoding="utf-8")
    built = invoke(frontends[0], src, "build", PREVIEW, "--target", "web", "-o", html)
    assert not built.returncode, built
    content = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    script.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + content + "\nfor(let i=0;i<3;i++){console.log(root.children[0].children[0].children[1].textContent);"
        "_act_raise_value();}\n", encoding="utf-8")
    r = subprocess.run([node, script], capture_output=True, timeout=30)
    assert (r.returncode, r.stdout, r.stderr) == (0, b"3/3/3\n3/7/7\n3/10.0/10.0\n", b""), r


def test_local_selection_survives_aliases_and_typed_json(tmp_path, frontends):
    import sys

    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    src = tmp_path / "local.bee"
    src.write_text("""let n = as_integer(next_line())
let v = keep_between(n, 1, 10.0)
let nested = let v = v in let alias = v in alias
print write_typed_json(v)
print write_typed_json(keep_between(n, 1, 10.0))
print let v = keep_between(n, 1, 10.0) in spell_value(v)
print let v = nested in write_typed_json(v)
print spell(let local = v in local)
print let v: Float = v in spell(v)
print write_json(v)
print write_json([{selected = nested}, {selected = 2.0}])
let row = {selected = nested}
let from_field = row.selected
print spell(from_field)
print write_typed_json(row)
print write_typed_json([v, 3.0])
print write_typed_json({next_line(): keep_between(as_integer(next_line()), 1, 10.0)})
print next_line()
""", encoding="utf-8")
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    for target, runtime in (("py", sys.executable), ("js-exact", node), ("js", node)):
        artifact = tmp_path / (target + (".py" if target == "py" else ".cjs"))
        result = invoke(frontends[0], src, "build", PREVIEW, "--target", target, "-o", artifact)
        assert not result.returncode, result
        commands.append([runtime, artifact])
    for n, value in ((3, "3"), (20, "10.0")):
        data = f"{n}\nselected\n{n}\nlast\n"
        obj = '{"selected": ' + value + '}'
        compact = '[{"selected":' + value + '},{"selected":2.0}]'
        expected = (f"{value}\n" * 5 + f"{float(value)}\n{value}\n{compact}\n"
                    f"{value}\n{obj}\n[{value}, 3.0]\n{obj}\nlast\n")
        for cmd in commands:
            r = subprocess.run(cmd, input=data, text=True, capture_output=True, timeout=30)
            assert (r.returncode, r.stdout, r.stderr) == (0, expected, ""), r
    # Selecting a value must not circumvent ordinary JS's checked Int boundary.
    r = subprocess.run([node, tmp_path / "js.cjs"], input=f"{2**53 + 1}\n", text=True,
                       capture_output=True, timeout=30)
    assert r.returncode and not r.stdout and "exact range" in r.stderr, r
