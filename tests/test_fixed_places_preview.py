"""Both preview paths bound fixed precision without changing older Comb."""
import json
import os
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_rejects_fixed_precision_over_budget_before_build(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    delivery = tmp_path / "previous.hive"
    delivery.write_bytes(b"already published")
    for p in (4097, 18446744073709551618):
        source.write_text(f"let places = {p}\nprint show_decimals(123.25, places)\n", encoding="utf-8")
        for frontend in frontends:
            for action, args in (("check", ()), ("build", ("--target", "hive", "-o", delivery))):
                result = invoke(frontend, source, action, PREVIEW, *args)
                assert result.returncode == 1 and "decimals must be <= 4096" in result.stderr, result
                assert delivery.read_bytes() == b"already published"


def test_preview_checks_runtime_precision_before_print_in_a_sealed_invoice(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text("""record Invoice { amount: Float, precision: Int }
let row: Invoice = read_json(read_input())
print show_decimals(row.amount, row.precision)
""", encoding="utf-8")
    def verify(cmd, env=None):
        def run(precision):
            return subprocess.run(cmd, input=json.dumps({"amount": 123.25, "precision": precision}).encode(),
                                  env=env, capture_output=True, timeout=30)
        for precision, expected in ((2, b"123.25\n"), (4096, b"123.25"+b"0"*4094+b"\n")):
            ok = run(precision)
            assert (ok.returncode, ok.stdout, ok.stderr) == (0, expected, b""), ok
        for precision in (-1, 4097, 18446744073709551618):
            fail = run(precision)
            assert fail.returncode == 1 and not fail.stdout and b"decimals must be between 0 and 4096" in fail.stderr, fail
    archives = []
    for i, frontend in enumerate(frontends):
        verify([*frontend, "run", source, "--edition", PREVIEW])
        archive = tmp_path / f"invoice-{i}.hive"
        built = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 0, built
        archives.append(archive)
    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        verify([*frontends[1], "run", archive], clean)


def test_preview_js_and_web_use_fixed_binary64_rounding(tmp_path, frontends):
    import shutil

    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("install Node to check the JavaScript output")
    amounts = ("1.125", "-2.5", "-0.0", "1000000000000000000000.0", "123.25")
    precisions = (2, 0, 2, 2, 101)
    calls = [f"show_decimals({a}, {d})" for a, d in zip(amounts, precisions, strict=True)]
    expected = ["1.12", "-2", "-0.00", "1000000000000000000000.00", "123.25" + "0" * 99]
    cli = tmp_path / "report.bee"
    cli.write_text("".join(f"print {call}\n" for call in calls))
    for backend in ("py", "js"):
        run = invoke(frontends[0], cli, "run", PREVIEW, "--backend", backend)
        assert not run.returncode and not run.stderr and run.stdout.splitlines() == expected, run

    cli.write_text(
        "fn format(value: Float, precision: Int) -> Text = show_decimals(value, precision)\n"
        "print format(123.25, 4097)\n"
    )
    invalid = invoke(frontends[0], cli, "run", PREVIEW, "--backend", "js")
    assert invalid.returncode and not invalid.stdout, invalid
    assert "decimals must be between 0 and 4096" in invalid.stderr, invalid

    page = tmp_path / "page.bee"
    page.write_text(
        'view app() = page(title: "Prices", ['
        + ", ".join(f'metric("row {i}", {call})' for i, call in enumerate(calls))
        + "])\n"
    )
    html = tmp_path / "page.html"
    build = invoke(frontends[0], page, "build", PREVIEW, "--target", "web", "-o", html)
    assert not build.returncode, build
    script = html.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    # Run the generated app and mount its metrics without requiring a browser in CI.
    runner = tmp_path / "render.cjs"
    runner.write_text(
        """const root = makeNode();
function makeNode() {
  return { children: [], appendChild(x) { this.children.push(x); },
    append(...xs) { this.children.push(...xs); }, setAttribute() {},
    replaceChildren(...xs) { this.children = xs; } };
}
globalThis.document = { createElement: makeNode, getElementById: () => root };
"""
        + script
        + "\nconsole.log(JSON.stringify(root.children[0].children.map(n => n.children[1].textContent)));\n",
        encoding="utf-8",
    )
    render = subprocess.run([node, runner], capture_output=True, check=True, timeout=30)
    assert not render.stderr and json.loads(render.stdout) == expected
