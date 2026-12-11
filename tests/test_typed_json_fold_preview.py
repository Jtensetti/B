"""The non-retaining reducer preserves decoding, assertion, and effect order."""
import json
import subprocess
import sys

from b_lang import native


PROGRAM = """record Row { duration: Int, category: Text }
let rows: List[Row] = read_json(read_input())
assert tally(rows) <= LIMIT
let report = summarize entry in rows {
    count: count
    backup_ms: sum entry.duration where entry.category == "backup"
}
print write_typed_json(report)
"""


def test_typed_json_fold_replays_edition_and_exact_large_numbers(tmp_path):
    engine = native.engine()
    source = tmp_path / "rollup.bee"
    pins = {}
    source.write_text(PROGRAM.replace("LIMIT", "3"))
    for label, compiler in (("native", [engine]), ("reference", [sys.executable, "-m", "b_lang.cli"])):
        for edition in ("0.38", "0.39-preview"):
            hive = tmp_path / f"{label}-{edition}.hive"
            subprocess.run([*compiler, "build", source, "--edition", edition, "--target", "hive", "-o", hive],
                           check=True, capture_output=True, timeout=30)
            pins[label, edition] = hive
    source.unlink()
    info = b'[{"duration":9223372036854775807,"category":"backup"},{"duration":18446744073709551617,"category":"backup"}]'
    for hive in pins.values():
        result = subprocess.run([engine, "run", hive], input=info, capture_output=True, timeout=30)
        assert not result.returncode and not result.stderr
        assert json.loads(result.stdout) == {"count": 2, "backup_ms": 27670116110564327424}


def test_json_fold_validates_whole_array_before_row_cap(tmp_path):
    engine = native.engine()
    source = tmp_path / "rollup.bee"
    source.write_text(PROGRAM.replace("LIMIT", "0"))
    for contents, want in [
        (b'[{"duration":1,"category":"backup"}]', b"E_ASSERT: B assertion failed"),
        (b'[{"duration":1,"category":"backup"},{"duration":"bad","category":"backup"}]', b"E_TYPE: expected Int"),
        (br'[{"duration":1,"category":"\uD800"}]', b"E_VALUE: Invalid JSON input: unpaired Unicode surrogate"),
    ]:
        r = subprocess.run([engine, "run", source, "--edition", "0.39-preview"], input=contents,
                           capture_output=True, timeout=30)
        assert r.returncode and not r.stdout and want in r.stderr


def test_a_reused_list_still_retains_its_rows(tmp_path):
    engine = native.engine()
    source = tmp_path / "rollup.bee"
    source.write_text(PROGRAM.replace("LIMIT", "10") + 'print tally(rows)\n')
    r = subprocess.run([engine, "run", source, "--edition", "0.39-preview"],
                       input=b'[{"duration":15,"category":"backup"}]', capture_output=True, timeout=30)
    assert not r.returncode and not r.stderr and r.stdout.splitlines()[1] == b"1"
    assert json.loads(r.stdout.splitlines()[0]) == {"count": 1, "backup_ms": 15}
