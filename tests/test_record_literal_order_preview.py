"""Both preview compilers agree on the two anonymous record spellings."""
import os
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_equals_records_sort_keys_and_keep_other_record_order(tmp_path, frontends):
    source = tmp_path / "report.bee"
    source.write_text('''let report = {source = "meter", buckets = [{zone = "north", warning = 4}]}
let written = record {zone: "north", warning: 4}
let readings = {zone = next_line(), status = next_line()}
print write_typed_json(report.buckets[0])
print write_typed_json(report.buckets[90])
print write_typed_json(written)
print write_typed_json(readings)
''', encoding="utf-8")
    expected = ('{"warning": 4, "zone": "north"}\nnull\n'
                '{"zone": "north", "warning": 4}\n'
                '{"status": "first", "zone": "second"}\n')
    data = "first\nsecond\n"

    def replay(command, env=None):
        result = subprocess.run(command, input=data, capture_output=True, text=True, timeout=30, env=env)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    archives = []
    for i, front in enumerate(frontends):
        replay([*front, "run", source, "--edition", PREVIEW])
        delivery = tmp_path / f"report-{i}.hive"
        built = invoke(front, source, "build", PREVIEW, "--target", "hive", "-o", delivery)
        assert built.returncode == 0, built
        archives.append(delivery)
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for delivery in archives:
        replay([*frontends[1], "run", delivery], receiver)


def test_native_equals_record_order_preserves_038_semantics(tmp_path, frontends):
    source = tmp_path / "old.bee"
    source.write_text('print write_typed_json({zone = "north", warning = 4})\n', encoding="utf-8")
    result = invoke(frontends[1], source, "run", "0.38")
    assert (result.returncode, result.stdout, result.stderr) == (0, '{"zone": "north", "warning": 4}\n', ""), result


def test_preview_contextual_records_preserve_evaluation_and_normalize_named_values(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text('''record Line { paid: Float, label: Text }
record Invoice { number: Text, lines: List[Line] }
record Readings { zone: Text, status: Text }
let row: Invoice = {lines = [{label = "Malmö", paid = 25}], number = "Å-42"}
let alternative: Option[Invoice] = if true then record {lines: [], number: "Å-43"} else none
let equals: Readings = {zone = next_line(), status = next_line()}
let explicit: Readings = record {status: next_line(), zone: next_line()}
print write_typed_json(row)
print write_typed_json(alternative)
print write_typed_json(equals)
print write_typed_json(explicit)
''', encoding="utf-8")
    expected = ('{"number": "Å-42", "lines": [{"paid": 25.0, "label": "Malmö"}]}\n'
                '{"number": "Å-43", "lines": []}\n'
                '{"zone": "north", "status": "ready"}\n'
                '{"zone": "south", "status": "pending"}\n')
    data = "ready\nnorth\npending\nsouth\n"

    def replay(command, env=None):
        result = subprocess.run(command, input=data, capture_output=True, text=True, timeout=30, env=env)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    archives = []
    for i, front in enumerate(frontends):
        replay([*front, "run", source, "--edition", PREVIEW])
        delivery = tmp_path / f"invoice-{i}.hive"
        built = invoke(front, source, "build", PREVIEW, "--target", "hive", "-o", delivery)
        assert built.returncode == 0, built
        archives.append(delivery)
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for delivery in archives:
        replay([*frontends[1], "run", delivery], receiver)


def test_named_equals_literal_keeps_type_and_input_order(tmp_path, frontends):
    source = tmp_path / "draft.bee"
    source.write_text('''record Line { paid: Float, name: Text }
record Draft { index: Int, lines: List[Line], note: Option[Text] }
record Readings { zone: Text, status: Text }
let draft = Draft { lines = [{name = "Malmö", paid = 25}], index = 9007199254740993 }
let values = Readings { zone = next_line(), status = next_line() }
print write_typed_json(draft)
print write_typed_json(values)
''', encoding="utf-8")
    expected = ('{"index": 9007199254740993, "lines": [{"paid": 25.0, "name": "Malmö"}], "note": null}\n'
                '{"zone": "north", "status": "ready"}\n')

    def replay(command, env=None):
        result = subprocess.run(command, input="ready\nnorth\n", capture_output=True,
                                text=True, timeout=30, env=env)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    archives = []
    for i, front in enumerate(frontends):
        replay([*front, "run", source, "--edition", PREVIEW])
        delivery = tmp_path / f"named-{i}.hive"
        built = invoke(front, source, "build", PREVIEW, "--target", "hive", "-o", delivery)
        assert built.returncode == 0, built
        archives.append(delivery)
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for delivery in archives:
        replay([*frontends[1], "run", delivery], receiver)
