"""Nested list literals validate elements in the declared Bee type."""
import json
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_static_type_reaches_nested_invoice_list_elements(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    body = """record Invoice { number: Int, note: Option[Text] }
let batches: List[List[Invoice]] = [[
    read_json(FIRST), read_json(SECOND)
]]
print write_typed_json(batches)
"""

    def case(first, second):
        source.write_text(body.replace("FIRST", json.dumps(first)).replace("SECOND", json.dumps(second)),
                          encoding="utf-8")

    case('{"number":"8"}', "not json")
    for frontend in frontends:
        bad = invoke(frontend, source, "run", PREVIEW)
        assert bad.returncode and not bad.stdout and "expected int" in bad.stderr.lower(), bad

    case('{"number":9007199254740993}', '{"number":12,"note":"paid"}')
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode and "needs one input and a target type" in frozen.stderr, frozen
    expected = '[[{"number": 9007199254740993, "note": null}, {"number": 12, "note": "paid"}]]\n'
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


def test_preview_list_wildcards_keep_inferred_record_shapes(tmp_path, frontends):
    source = tmp_path / "loose.bee"
    source.write_text(
        """let rows: List[Any] = [{number = 8}]
let batches: List[List[Any]] = [[{number = 9}]]
let nullable: List[Option[Any]] = [none, {number = 10}]
let parsed: List[Any] = [read_json("11")]
print write_typed_json(rows)
print write_typed_json(batches)
print write_typed_json(nullable)
print write_typed_json(parsed)
""",
        encoding="utf-8",
    )
    expected = '[{"number": 8}]\n[[{"number": 9}]]\n[null, {"number": 10}]\n[11]\n'
    archives = []
    for i, frontend in enumerate(frontends):
        out = invoke(frontend, source, "run", PREVIEW)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
        archive = tmp_path / f"loose-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for path in archives:
        out = subprocess.run([*frontends[1], "run", path], capture_output=True, text=True, timeout=30)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out


def test_preview_optional_invoice_list_stops_at_first_bad_row(tmp_path, frontends):
    source = tmp_path / "optional.bee"
    body = """record Invoice { number: Int }
let maybe: Option[List[Invoice]] = [read_json(FIRST), read_json(SECOND)]
let absent: Option[List[Invoice]] = none
print write_typed_json(maybe)
print write_typed_json(absent)
"""

    def case(first, second):
        source.write_text(body.replace("FIRST", json.dumps(first)).replace("SECOND", json.dumps(second)),
                          encoding="utf-8")

    case('{"number":"8"}', "not json")
    for frontend in frontends:
        error = invoke(frontend, source, "run", PREVIEW)
        assert error.returncode and not error.stdout and "expected int" in error.stderr.lower(), error

    case('{"number":9007199254740993}', '{"number":12}')
    expected = '[{"number": 9007199254740993}, {"number": 12}]\nnull\n'
    archives = []
    for i, frontend in enumerate(frontends):
        out = invoke(frontend, source, "run", PREVIEW)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
        archive = tmp_path / f"optional-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for path in archives:
        out = subprocess.run([*frontends[1], "run", path], capture_output=True, text=True, timeout=30)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out


def test_preview_preserves_missing_readings_when_a_numeric_collection_widens(tmp_path, frontends):
    import os

    source = tmp_path / "readings.bee"
    source.write_text("""let original: Option[Int] = 9007199254740991
let levels: List[Option[Float]] = [0, none, 2.25]
let nested: List[List[Option[Float]]] = [[none, original], [2.25]]
let channels: Dict[Text, Option[Float]] = {"basement": original, "attic": none, "hall": -1.25}
print write_typed_json(levels)
print write_typed_json(nested)
print write_typed_json(channels)
""", encoding="utf-8")
    outputs = []
    expected = ('[0.0, null, 2.25]\n[[null, 9007199254740991.0], [2.25]]\n'
                '{"basement": 9007199254740991.0, "attic": null, "hall": -1.25}\n')
    for i, frontend in enumerate(frontends):
        out = invoke(frontend, source, "run", PREVIEW)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
        hive = tmp_path / f"report-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", hive)
        assert sealed.returncode == 0, sealed
        outputs.append(hive)
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode and "incompatible Option[Int] and Float" in frozen.stderr, frozen
    source.write_text("let readings: List[Option[Float]] = [0, none, \"not a reading\"]\n", encoding="utf-8")
    for frontend in frontends:
        invalid = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", tmp_path / "invalid.hive")
        assert invalid.returncode and "E_TYPE" in invalid.stderr
        assert not (tmp_path / "invalid.hive").exists()
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for hive in outputs:
        out = subprocess.run([*frontends[1], "run", hive], env=receiver, capture_output=True, text=True, timeout=30)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
