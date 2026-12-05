"""Preview match arms retain the common type and reject ambiguous bindings."""
import subprocess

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
