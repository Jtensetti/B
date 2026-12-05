"""A copied record keeps the base schema when updated."""
from pathlib import Path
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_record_update_keeps_schema_and_original_in_hive(tmp_path, frontends):
    fixture = Path(__file__).parent / "native_fixtures/editions/invoice-record-update-039.bee"
    source = tmp_path / "invoice.bee"
    source.write_bytes(fixture.read_bytes())
    expected = (
        '{"number": 9007199254740993, "tags": ["old"], "paid": 0.0, "fee": null}\n'
        '{"number": 9007199254740993, "tags": ["new"], "paid": 25.0, "fee": 7.0}\n'
        "25.0\n7.0\n"
    )

    def assert_runs(cmd, name, *flags):
        good = subprocess.run([*cmd, "run", name, *flags], input='["new"]\n',
                              capture_output=True, text=True, timeout=30)
        assert not good.returncode and not good.stderr and good.stdout == expected, good
        bad = subprocess.run([*cmd, "run", name, *flags], input="[1]\n",
                             capture_output=True, text=True, timeout=30)
        assert bad.returncode and not bad.stdout and "expected text" in bad.stderr.lower(), bad

    archives = []
    for i, cmd in enumerate(frontends):
        checked = invoke(cmd, source, "check")
        assert checked.returncode == 0, checked
        assert_runs(cmd, source, "--edition", PREVIEW)
        path = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", path)
        assert sealed.returncode == 0, sealed
        archives.append(path)
    source.unlink()
    for path in archives:
        assert_runs(frontends[1], path)


@pytest.mark.parametrize(("change", "code"), [
    ('paid: "wrong"', "E_TYPE"),
    ('never: 1', "E_NAME"),
    ('paid: 1, paid: 2', "E_NAME"),
])
def test_preview_record_update_rejects_bad_fields(tmp_path, frontends, change, code):
    source = tmp_path / "update.bee"
    source.write_text(f"record Invoice {{ paid: Float }}\nlet row = Invoice(0.0)\n"
                      f"let next_invoice = row with {{{change}}}\n",
                      encoding="utf-8")
    keep = tmp_path / "prior.hive"
    keep.write_bytes(b"existing delivery")
    for cmd in frontends:
        rejected = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", keep)
        assert rejected.returncode and code in rejected.stderr, rejected
        assert keep.read_bytes() == b"existing delivery"


def test_preview_contextual_record_inside_optional_field(tmp_path, frontends):
    source = tmp_path / "nested.bee"
    source.write_text(
        """record Inner { x: Int }
record Outer { inner: Option[Inner] }
let row = Outer(inner: record { x: 1 })
print write_typed_json(row)
let next_row = row with { inner: record { x: 9007199254740993 } }
print write_typed_json(next_row)
let empty = next_row with {inner: none}
print write_typed_json(empty)
""",
        encoding="utf-8",
    )
    want = ('{"inner": {"x": 1}}\n'
            '{"inner": {"x": 9007199254740993}}\n'
            '{"inner": null}\n')
    archives = []
    for i, cmd in enumerate(frontends):
        actual = invoke(cmd, source, "run")
        assert actual.returncode == 0 and not actual.stderr and actual.stdout == want, actual
        output = tmp_path / f"nested-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", output)
        assert sealed.returncode == 0, sealed
        archives.append(output)
    source.unlink()
    for path in archives:
        actual = subprocess.run([*frontends[1], "run", path], capture_output=True, text=True, timeout=30)
        assert actual.returncode == 0 and not actual.stderr and actual.stdout == want, actual
