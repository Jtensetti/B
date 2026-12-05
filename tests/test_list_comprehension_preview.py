"""Typed list comprehensions check JSON rows in input order."""
import json
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_comprehension_checks_each_input_before_reading_the_next(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    invoice = """record Invoice { number: Int, note: Option[Text] }
let rows: List[Text] = ROWS
let parsed: List[Invoice] = [read_json(row) for row in rows]
print write_typed_json(parsed)
"""
    malformed = ['{"number":"8"}', "not json"]
    source.write_text(invoice.replace("ROWS", json.dumps(malformed)), encoding="utf-8")
    for frontend in frontends:
        bad = invoke(frontend, source, "run", PREVIEW)
        assert bad.returncode and not bad.stdout and "expected int" in bad.stderr.lower(), bad

    valid = ['{"number":9007199254740993}', '{"note":"paid","number":8}']
    source.write_text(invoice.replace("ROWS", json.dumps(valid)), encoding="utf-8")
    old = invoke(frontends[1], source, "check", "0.38")
    assert old.returncode and "needs one input and a target type" in old.stderr, old

    expected = '[{"number": 9007199254740993, "note": null}, {"number": 8, "note": "paid"}]\n'
    archives = []
    for i, frontend in enumerate(frontends):
        out = invoke(frontend, source, "run", PREVIEW)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
        archive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for archive in archives:
        out = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
