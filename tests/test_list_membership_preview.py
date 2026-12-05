"""List membership compares numeric and optional values without converting them."""
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_list_membership_preserves_exact_invoice_ids(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text("let " + """ids: List[Int] = [2147483647, 9007199254740993]
let normalized: List[Float] = [9007199254740992.0]
let missing: Option[Int] = none
let confirmed: Option[Int] = 2147483647
print 2147483647.0 in ids
print 9007199254740992.0 in ids
print 9007199254740993 in normalized
print missing in ids
print confirmed in ids
print [1.0] in [[1], [2]]
""", encoding="utf-8")
    expected = "True\nFalse\nFalse\nFalse\nTrue\nTrue\n"
    old = invoke(frontends[1], source, "check", "0.38")
    assert old.returncode and "E_TYPE:" in old.stderr, old
    archives = []
    for i, frontend in enumerate(frontends):
        result = invoke(frontend, source, "run", PREVIEW)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        archive = tmp_path / f"invoice-{i}.hive"
        result = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert result.returncode == 0, result
        archives.append(archive)
    source.unlink()
    for archive in archives:
        result = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_preview_membership_still_rejects_unrelated_value_types(tmp_path, frontends):
    source = tmp_path / "bad.bee"
    archive = tmp_path / "existing.hive"
    archive.write_bytes(b"prior delivery")
    for needle in ('"2147483647"', "true"):
        source.write_text(f"print {needle} in [2147483647]\n")
        for frontend in frontends:
            result = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
            assert result.returncode and "E_TYPE:" in result.stderr, result
            assert archive.read_bytes() == b"prior delivery"
