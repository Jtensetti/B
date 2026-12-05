"""A typed dictionary reports bad values before evaluating later entries."""
import json
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_dict_keeps_typed_invoice_boundary_and_unconstrained_records(tmp_path, frontends):
    source = tmp_path / "keyed.bee"
    body = """record Invoice { number: Int }
let keyed: Option[Dict[Text, Invoice]] = {"first": read_json(FIRST), "later": read_json(SECOND)}
let loose: Dict[Text, Option[Any]] = {"missing": none, "extra": {other = 3}}
print write_typed_json(keyed)
print write_typed_json(loose)
"""

    def case(first, second):
        source.write_text(body.replace("FIRST", json.dumps(first)).replace("SECOND", json.dumps(second)),
                          encoding="utf-8")

    case('{"number":"8"}', "not json")
    for frontend in frontends:
        bad = invoke(frontend, source, "run", PREVIEW)
        assert bad.returncode and not bad.stdout and "expected int" in bad.stderr.lower(), bad

    case('{"number":9007199254740993}', '{"number":12}')
    expected = '{"first": {"number": 9007199254740993}, "later": {"number": 12}}\n'
    expected += '{"missing": null, "extra": {"other": 3}}\n'
    archives = []
    for i, frontend in enumerate(frontends):
        out = invoke(frontend, source, "run", PREVIEW)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
        archive = tmp_path / f"keyed-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for path in archives:
        out = subprocess.run([*frontends[1], "run", path], capture_output=True, text=True, timeout=30)
        assert (out.returncode, out.stdout, out.stderr) == (0, expected, ""), out
