"""The non-retaining reducer preserves decoding, assertion, and effect order."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from b_lang import native
from scripts.release_interop import replay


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


def test_streamed_and_retained_records_share_typed_field_rules(tmp_path):
    engine = Path(native.engine()).resolve()
    source = tmp_path / "jobs.bee"
    # Cross the row block boundary and evict both cached key spellings.
    inputs = [b'{"duration":4,"category":"other"}',
              br'{"categ\u006fry":"backup","duration":-7}',
              b'{"duration" : 18446744073709551617, "category":"backup"}']
    prefix = b",".join(inputs * 100)
    valid = b"[" + prefix + b"]"
    invalid = b"[" + prefix + b',{"category":"backup","duration":false}]'
    for keep in (False, True):
        source.write_text(PROGRAM.replace("LIMIT", "300") + ("print tally(rows)\n" if keep else ""))
        archives = []
        for label, compiler in (("engine", [engine]), ("reader", [sys.executable, "-m", "b_lang.cli"])):
            hive = tmp_path / f"{label}-{keep}.hive"
            subprocess.run([*compiler, "build", source, "--edition", "0.39-preview",
                            "--target", "hive", "-o", hive], check=True, capture_output=True, timeout=60)
            archives.append((hive, hashlib.sha256(hive.read_bytes()).hexdigest()))
        source.unlink()
        for hive, pin in archives:
            result = replay(engine, hive, pin, valid)
            assert not result.returncode and not result.stderr, result
            lines = result.stdout.splitlines()
            assert json.loads(lines[0]) == {"count": 300, "backup_ms": 100 * (2**64 - 6)}
            assert lines[1:] == ([b"300"] if keep else [])
            result = replay(engine, hive, pin, invalid)
            assert result.returncode and not result.stdout and b"E_TYPE" in result.stderr, result
