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
