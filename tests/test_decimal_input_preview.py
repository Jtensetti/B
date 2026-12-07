"""New Preview Comb agrees on decimal text; old Comb keeps its meaning."""
import json
import os
import subprocess
import sys

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_decimal_text_is_portable_to_hive(tmp_path, frontends):
    source = tmp_path / "input.bee"
    source.write_text("let field: Text = read_input()\n"
                      "print write_typed_json(as_decimal(field))\n", encoding="utf-8")
    good = {
        "１２.５": 12.5,
        "١٢.٥e-1": 1.25,
        "  +1_2.5e+1\t": 125.0,
        "\u00a0-０.０\u2003": -0.0,
        ".5": 0.5,
        "5.": 5.0,
        "1e-500": 0.0,
        "𝟏𝟐.𝟓": 12.5,
        "\U00011f54.\U00011f55": 4.5,
    }
    bad = ("0x1.8p+2", "-0X1p0", "1__2", "1e_2", "²", "٣٫٥", "\U00010d40", "NaN", "1e999", "")
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))

    def verify(cmd, env=None):
        for value, expected in good.items():
            reply = subprocess.run(cmd, input=value.encode(), env=env, capture_output=True, timeout=30)
            assert reply.returncode == 0 and not reply.stderr and json.loads(reply.stdout) == expected, reply
            if value.startswith("\u00a0-"):
                assert reply.stdout.strip() == b"-0.0", reply
        for value in bad:
            reply = subprocess.run(cmd, input=value.encode(), env=env, capture_output=True, timeout=30)
            assert reply.returncode and not reply.stdout and reply.stderr, reply

    archives = []
    for i, frontend in enumerate(frontends):
        verify([*frontend, "run", source, "--edition", PREVIEW])
        if i == 0:
            verify([*frontend, "run", source, "--edition", PREVIEW, "--backend", "native"])
            exported = tmp_path / "exported_decimal_app.py"
            generated = invoke(frontend, source, "build", PREVIEW, "--target", "py", "-o", exported)
            assert not generated.returncode, generated
            verify([sys.executable, exported])
        archive = tmp_path / f"report-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert not sealed.returncode, sealed
        archives.append(archive)
    source.unlink()
    for archive in archives:
        verify([*frontends[1], "run", archive], clean)


def test_decimal_hex_legacy_native_comb_is_unchanged(tmp_path, frontends):
    # Frozen 0.38 native accepted hexadecimal decimals. A new compiler must
    # not reinterpret a plain to_float opcode in an old sealed program.
    source = tmp_path / "old.bee"
    source.write_text('print as_decimal("0x1.8p+2")\n')
    archive = tmp_path / "old.hive"
    native = frontends[1]
    sealed = invoke(native, source, "build", "0.38", "--target", "hive", "-o", archive)
    assert not sealed.returncode, sealed
    source.unlink()
    reply = subprocess.run([*native, "run", archive], capture_output=True, text=True, timeout=30)
    assert (reply.returncode, reply.stdout, reply.stderr) == (0, "6.0\n", ""), reply


def test_preview_decimal_conversion_retains_keeping_independence(tmp_path, frontends):

    source = tmp_path / "keeping.bee"
    report = '''fn gate(flag: Bool) -> Bool pure = false
fn amount(x: Text) -> Float pure = as_decimal(x)
fn invoice(x: Text) -> Float pure = amount(x)
also gate(true) keeping invoice
print invoice("１２.５")
'''
    source.write_text(report, encoding="utf-8")
    archives = []
    for i, frontend in enumerate(frontends):
        checked = invoke(frontend, source, "check", PREVIEW)
        assert not checked.returncode, checked
        archive = tmp_path / f"keeping-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert not sealed.returncode, sealed
        archives.append(archive)
        changed = tmp_path / f"dependent-{i}.bee"
        changed.write_text(report.replace("pure = as_decimal(x)",
                           "pure = as_decimal(if gate(true) then x else \"0.0\")"), encoding="utf-8")
        denied = invoke(frontend, changed, "check", PREVIEW)
        assert denied.returncode and "E_KEEPING" in denied.stderr and "gate" in denied.stderr, denied
    source.unlink()
    for archive in archives:
        result = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, "12.5\n", ""), result


def test_preview_decimal_text_in_generated_javascript_and_web(tmp_path, frontends):
    import shutil

    node = shutil.which("node")
    if not node:
        import pytest

        pytest.skip("install Node to run the generated JavaScript")
    source = tmp_path / "input.bee"
    js = tmp_path / "app.cjs"
    source.write_text("print show_decimals(as_decimal(read_input()), 2)\n", encoding="utf-8")
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", js)
    assert not built.returncode, built
    for value, expected in {
        "\x85+١_٢.٥e-1\x85": b"1.25\n",
        "１２.５": b"12.50\n",
        "\u00a0-０.０\u2003": b"-0.00\n",
        "\U00011f54.\U00011f55": b"4.50\n",
    }.items():
        result = subprocess.run([node, js], input=value.encode(), capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
    for value in ("\ufeff1.0", "0x1.8p+2", "1__2", "1e_2", "٣٫٥", "\U00010d40", "1e999"):
        result = subprocess.run([node, js], input=value.encode(), capture_output=True, timeout=30)
        assert result.returncode and not result.stdout and b"Float" in result.stderr, result

    # Execute the generated Web program, including the actual metric render.
    source.write_text(
        'fn amount() -> Float = as_decimal("１２.５")\n'
        'view app() = page(title: "Prices", [metric("Value", show_decimals(amount(), 2))])\n',
        encoding="utf-8",
    )
    html = tmp_path / "prices.html"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", html)
    assert not built.returncode, built
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    js.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8",
    )
    result = subprocess.run([node, js], capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"12.50\n", b""), result


def test_preview_integer_text_agrees_in_native_hosted_js_and_web(tmp_path, frontends):
    import shutil

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("install Node to run the generated JavaScript")
    source = tmp_path / "count.bee"
    js = tmp_path / "integer.cjs"
    source.write_text("print as_integer(read_input())\n", encoding="utf-8")
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", js)
    assert not built.returncode, built
    for cmd in ([*frontends[0], "run", source, "--edition", PREVIEW],
                [*frontends[1], "run", source, "--edition", PREVIEW], [node, js]):
        for value, expected in {
            "\x85+42\x85": b"42\n",
            "\u2003-16\u3000": b"-16\n",
            "\t9007199254740991\n": b"9007199254740991\n",
            " +000 ": b"0\n",
            "-0": b"0\n",
        }.items():
            result = subprocess.run(cmd, input=value.encode(), capture_output=True, timeout=30)
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
        for value in ("\ufeff42", "\x1c42", "１２", "1_000", "1e2", "+", " "):
            result = subprocess.run(cmd, input=value.encode(), capture_output=True, timeout=30)
            assert result.returncode and not result.stdout and b"Int" in result.stderr, result

    source.write_text("print show_decimals(as_integer(read_input()), 2)\n", encoding="utf-8")
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", js)
    assert not built.returncode, built
    result = subprocess.run([node, js], input=b"-0", capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"0.00\n", b""), result

    source.write_text(
        "fn label() -> Text = if as_integer(" + json.dumps("\x85+42\x85") + ') == 42 then "ok" else "wrong"\n'
        'view app() = page(title: "Counts", [metric("Value", label())])\n',
        encoding="utf-8",
    )
    html = tmp_path / "counts.html"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "web", "-o", html)
    assert not built.returncode, built
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    js.write_text(
        "const root=makeNode(); function makeNode(){return {children:[], "
        "appendChild(x){this.children.push(x)},append(...xs){this.children.push(...xs)},"
        "setAttribute(){},replaceChildren(...xs){this.children=xs}};}"
        "globalThis.document={createElement:makeNode,getElementById:()=>root};\n"
        + script + "\nconsole.log(root.children[0].children[0].children[1].textContent);\n",
        encoding="utf-8",
    )
    result = subprocess.run([node, js], capture_output=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"ok\n", b""), result
