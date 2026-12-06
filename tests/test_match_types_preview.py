"""Preview match arms retain the common type and reject ambiguous bindings."""
import json
import os
import subprocess
import sys

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_preserves_inferred_float_in_match_and_hive(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    # This intentionally differs in 0.38, so it is not a default-edition corpus fixture.
    source.write_text("enum " + """Invoice { Whole(amount: Int), Fractional(amount: Float) }
let total = match Invoice.Whole(25) {
  Invoice.Whole(n) => n,
  Invoice.Fractional(n) => n
}
let lines = match Invoice.Whole(12) {
  Invoice.Whole(n) => [n, 25],
  _ => [0.5]
}
print write_typed_json(total)
print write_typed_json(lines)
""", encoding="utf-8")
    expected = "25.0\n[12.0, 25.0]\n"
    old = tmp_path / "old.hive"
    native = frontends[1]
    result = invoke(native, source, "run", "0.38")
    assert (result.returncode, result.stdout, result.stderr) == (0, "25\n[12, 25]\n", "")
    assert not invoke(native, source, "build", "0.38", "--target", "hive", "-o", old).returncode
    archives = []
    for i, frontend in enumerate(frontends):
        result = invoke(frontend, source, "run", PREVIEW)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        archive = tmp_path / f"invoice-{i}.hive"
        result = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert result.returncode == 0, result
        archives.append(archive)
    source.unlink()
    for archive, output in [(old, "25\n[12, 25]\n"), *((path, expected) for path in archives)]:
        result = subprocess.run([*native, "run", archive], capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, output, ""), result


@pytest.mark.parametrize("names", ["n, n", "_b_hidden, n"])
def test_preview_rejects_bad_match_binders_without_new_artifact(tmp_path, frontends, names):
    source = tmp_path / "invoice.bee"
    archive = tmp_path / "kept.hive"
    source.write_text(
        "enum " + "Invoice { Range(first: Int, last: Int) }\n"
        f"print match Invoice.Range(25, 30) {{ Invoice.Range({names}) => n }}\n",
        encoding="utf-8",
    )
    archive.write_bytes(b"prior delivery")
    for frontend in frontends:
        result = invoke(frontend, source, "check", PREVIEW)
        assert result.returncode and "E_NAME:" in result.stderr, result
        result = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert result.returncode and "E_NAME:" in result.stderr, result
        assert archive.read_bytes() == b"prior delivery"


def test_preview_discard_keeps_outer_name_and_hive_agrees(tmp_path, frontends):
    source = tmp_path / "import.bee"
    source.write_text("enum " + """Imported { Row(first: Int, last: Int) }
let _: Text = "outer"
let first = match Imported.Row(25, 30) { Imported.Row(_, total) => _ }
let last = match Imported.Row(25, 30) { Imported.Row(_, total) => total }
print first
print last
""", encoding="utf-8")
    archives = []
    for i, frontend in enumerate(frontends):
        result = invoke(frontend, source, "run", PREVIEW)
        assert (result.returncode, result.stdout, result.stderr) == (0, "outer\n30\n", ""), result
        archive = tmp_path / f"outer-{i}.hive"
        result = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert not result.returncode, result
        archives.append(archive)
    old = tmp_path / "old.hive"
    native = frontends[1]
    result = invoke(native, source, "build", "0.38", "--target", "hive", "-o", old)
    assert not result.returncode, result
    source.unlink()
    for archive, output in [(old, "25\n30\n"), *((path, "outer\n30\n") for path in archives)]:
        result = subprocess.run([*native, "run", archive], capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, output, ""), result


def test_preview_cannot_read_a_discard_without_an_outer_binding(tmp_path, frontends):
    source = tmp_path / "counter.bee"
    source.write_text("enum " + """Event { Count(value: Int) }
print match Event.Count(7) { Event.Count(_) => _ }
""", encoding="utf-8")
    for frontend in frontends:
        result = invoke(frontend, source, "check", PREVIEW)
        assert result.returncode and "E_NAME:" in result.stderr, result


def test_preview_match_keeps_dynamic_results_until_the_typed_boundary(tmp_path, frontends):
    class_sources = '''enum Invoice { Report(total: Int), Draft(total: Int) }
let dynamic: Any = read_json("\\"unposted\\"")
let incoming: List[Any] = read_json("[\\"unposted row\\"]")
'''
    body = '''let label = match Invoice.Report(25) { Invoice.Report(n) => dynamic, Invoice.Draft(n) => n }
let rows = match Invoice.Report(25) { Invoice.Report(n) => incoming, Invoice.Draft(n) => [n] }
let approved: Int = match Invoice.Draft(25) { Invoice.Report(n) => dynamic, Invoice.Draft(n) => n }
print label
print rows[0]
print approved
'''
    invalid = 'let amount: Int = match Invoice.Report(25) { Invoice.Report(n) => dynamic, Invoice.Draft(n) => n }\nprint amount\n'
    source = tmp_path / "invoice-review.bee"
    binaries = []
    for i, frontend in enumerate(frontends):
        source.write_text(class_sources + body, encoding="utf-8")
        good = tmp_path / f"invoice-{i}.hive"
        direct = invoke(frontend, source, "run")
        assert (direct.returncode, direct.stdout, direct.stderr) == (0, "unposted\nunposted row\n25\n", ""), direct
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", good)
        assert not sealed.returncode, sealed

        source.write_text(class_sources + invalid, encoding="utf-8")
        bad = tmp_path / f"invalid-{i}.hive"
        refused = invoke(frontend, source, "run")
        assert refused.returncode and not refused.stdout and "expected int" in refused.stderr.lower(), refused
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", bad)
        assert not sealed.returncode, sealed

        source.write_text(class_sources + 'print write_typed_json(match Invoice.Draft(25) { Invoice.Report(n) => dynamic, Invoice.Draft(n) => n })\n', encoding="utf-8")
        untouched = good.read_bytes()
        rejected = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", good)
        assert rejected.returncode and "needs a typed value" in rejected.stderr.lower(), rejected
        assert good.read_bytes() == untouched
        binaries.append((good, bad))

    source.unlink()
    isolated = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if sys.platform == "win32":
        isolated.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for good, bad in binaries:
        run = subprocess.run([*frontends[1], "run", good], capture_output=True, text=True,
                             cwd=tmp_path, env=isolated, timeout=30)
        assert (run.returncode, run.stdout, run.stderr) == (0, "unposted\nunposted row\n25\n", ""), run
        refused = subprocess.run([*frontends[1], "run", bad], capture_output=True, text=True,
                                 cwd=tmp_path, env=isolated, timeout=30)
        assert refused.returncode and not refused.stdout and "expected int" in refused.stderr.lower(), refused


def test_preview_preserves_mixed_report_shapes_before_typed_use(tmp_path, frontends):
    setup = """enum Invoice { Report(total: Int), Draft(total: Int) }
let posted: Bool = read_json(read_input())
let state = if posted then Invoice.Report(125) else Invoice.Draft(125)
let amounts: Dict[Text, Int] = {"row": 125}
let statuses: Dict[Text, Text] = {"row": "unposted"}
let report = match state { Invoice.Report(n) => amounts, Invoice.Draft(n) => statuses }
"""
    output = """let rows = if posted then [[125]] else [["unposted"]]
print write_typed_json(report)
print write_typed_json(rows)
"""
    typed = """let verified: Dict[Text, Int] = report
let amount: Int = verified["row"] ?? 0
print amount
"""
    source = tmp_path / "report.bee"
    archived = []
    cases = (("review", output), ("approval", typed))

    def verify(command, operation, **kwargs):
        for posted, value in (("true", 125), ("false", "unposted")):
            result = subprocess.run(command, input=posted, capture_output=True, text=True, timeout=30, **kwargs)
            if operation == "review":
                assert result.returncode == 0 and not result.stderr, result
                assert [json.loads(line) for line in result.stdout.splitlines()] == [{"row": value}, [[value]]]
            elif posted == "true":
                assert (result.returncode, result.stdout, result.stderr) == (0, "125\n", ""), result
            else:
                assert result.returncode and not result.stdout and "expected int" in result.stderr.lower(), result

    for i, frontend in enumerate(frontends):
        for operation, body in cases:
            source.write_text(setup + body, encoding="utf-8")
            verify([*frontend, "run", source, "--edition", PREVIEW], operation)
            hive = tmp_path / f"{operation}-{i}.hive"
            built = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", hive)
            assert built.returncode == 0, built
            archived.append((hive, operation))
        source.write_text('print if true then 125 else "unposted"\n', encoding="utf-8")
        refused = invoke(frontend, source, "run")
        assert refused.returncode and not refused.stdout and "incompatible" in refused.stderr, refused

    source.unlink()
    isolated = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if sys.platform == "win32":
        isolated.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for hive, operation in archived:
        verify([*frontends[1], "run", hive], operation, cwd=tmp_path, env=isolated)
