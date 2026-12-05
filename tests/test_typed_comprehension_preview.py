"""Both preview compilers validate each imported record in a typed comprehension."""
import json
import os
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


@pytest.mark.parametrize(
    ("type_name", "comprehension", "output"),
    [
        ("Dict[Text, Invoice]", "{key: read_json(data) for key, data in rows where key != \"ignored\"}", {"a": {"number": 9007199254740993, "note": None}, "b": {"number": 8, "note": "paid"}}),
        ("Option[Dict[Text, Invoice]]", "{key: read_json(data) for key, data in rows where key != \"ignored\"}", {"a": {"number": 9007199254740993, "note": None}, "b": {"number": 8, "note": "paid"}}),
        ("Option[List[Invoice]]", "[read_json(data) for key, data in rows where key != \"ignored\"]", [{"number": 9007199254740993, "note": None}, {"number": 8, "note": "paid"}]),
    ],
    ids=["dict", "optional-dict", "optional-list"],
)
def test_preview_comprehension_rejects_bad_row_before_following_input(
    tmp_path, frontends, type_name, comprehension, output,
):
    source = tmp_path / "invoice.bee"
    optional = type_name if type_name.startswith("Option[") else f"Option[{type_name}]"
    invoice = (
        "record Invoice { number: Int, note: Option[Text] }\n"
        "let rows: Dict[Text, Text] = ROWS\n"
        f"let parsed: {type_name} = {comprehension}\n"
        f"let absent: {optional} = none\n"
        "print write_typed_json(parsed)\n"
        "print write_typed_json(absent)\n"
    )
    malformed = {"a": '{"number":"8"}', "b": "not json", "ignored": "also invalid"}
    source.write_text(invoice.replace("ROWS", json.dumps(malformed)), encoding="utf-8")
    for frontend in frontends:
        bad = invoke(frontend, source, "run", PREVIEW)
        assert bad.returncode and not bad.stdout and "expected int" in bad.stderr.lower(), bad

    valid = {"a": '{"number":9007199254740993}', "b": '{"number":8,"note":"paid"}', "ignored": "not json"}
    source.write_text(invoice.replace("ROWS", json.dumps(valid)), encoding="utf-8")
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode and "needs one input and a target type" in frozen.stderr, frozen
    archives = []
    for i, frontend in enumerate(frontends):
        answer = invoke(frontend, source, "run")
        assert answer.returncode == 0 and not answer.stderr, answer
        assert list(map(json.loads, answer.stdout.splitlines())) == [output, None]
        archive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        answer = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30, cwd=tmp_path, env=env)
        assert answer.returncode == 0 and not answer.stderr, answer
        assert list(map(json.loads, answer.stdout.splitlines())) == [output, None]


def test_preview_comprehension_keeps_any_structural_values_unconstrained(tmp_path, frontends):
    source = tmp_path / "inferred.bee"
    source.write_text(
        'let batch: Option[Dict[Text, Any]] = {key: {cents = n, status = "settled"} for key, n in {"a": 9007199254740993}}\n'
        'let rows: List[Any] = [{cents = n, status = "settled"} for n in [9007199254740993]]\n'
        'print write_typed_json(batch)\n'
        'print write_typed_json(rows)\n',
        encoding="utf-8",
    )
    row = {"cents": 9007199254740993, "status": "settled"}
    for frontend in frontends:
        answer = invoke(frontend, source, "run")
        assert answer.returncode == 0 and not answer.stderr, answer
        assert list(map(json.loads, answer.stdout.splitlines())) == [{"a": row}, [row]]
