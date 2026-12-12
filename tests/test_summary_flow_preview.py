"""An optional amount can be reduced once that reducer's guard proves it present."""
import json
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


INPUT = "let amounts: List[Option[Int]] = read_json(read_input())\n"


def test_preview_narrows_optional_values_only_after_their_filter(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text(
        INPUT
        + """let report = summarize cents in amounts {
  count_present: count where cents != none
  total: sum cents where cents != none
  positive: sum cents where cents != none and cents > 0
  lowest: min cents where not (cents == none) default 0
  highest: max cents where none != cents default 0
}
print write_typed_json(report)
""",
        encoding="utf-8",
    )
    cases = {
        "[null,9007199254740993,-7,4,null]\n": {
            "count_present": 3, "total": 9007199254740990,
            "positive": 9007199254740997, "lowest": -7, "highest": 9007199254740993,
        },
        "[null]\n": {"count_present": 0, "total": 0, "positive": 0, "lowest": 0, "highest": 0},
        "[]\n": {"count_present": 0, "total": 0, "positive": 0, "lowest": 0, "highest": 0},
    }

    def assert_runs(cmd, file, *flags):
        for data, expected in cases.items():
            run = subprocess.run([*cmd, "run", file, *flags], input=data, capture_output=True, text=True, timeout=30)
            assert not run.returncode and not run.stderr and json.loads(run.stdout) == expected, run

    archives = []
    for i, cmd in enumerate(frontends):
        frozen = invoke(cmd, source, "check", "0.38")
        assert frozen.returncode == 1 and "E_TYPE" in frozen.stderr, frozen
        checked = invoke(cmd, source, "check")
        assert checked.returncode == 0, checked
        assert_runs(cmd, source, "--edition", PREVIEW)
        archive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for archive in archives:
        assert_runs(frontends[1], archive)


@pytest.mark.parametrize("reducer", [
    "sum cents where cents == none",
    "sum cents where cents != none or true",
    "sum cents",
])
def test_preview_never_borrows_a_sibling_reducers_guard(tmp_path, frontends, reducer):
    source = tmp_path / "invalid.bee"
    source.write_text(
        INPUT + f"print summarize cents in amounts {{ present: count where cents != none; total: {reducer} }}\n",
        encoding="utf-8",
    )
    archive = tmp_path / "approved.hive"
    archive.write_bytes(b"approved snapshot")
    for cmd in frontends:
        rejected = invoke(cmd, source, "check")
        assert rejected.returncode == 1 and "E_TYPE" in rejected.stderr, rejected
        rejected = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert rejected.returncode == 1 and "E_TYPE" in rejected.stderr, rejected
        assert archive.read_bytes() == b"approved snapshot"


@pytest.mark.parametrize("item_type, expression", [
    ("Int", "min item default 1.0"),
    ("Any", "max item default -1.5"),
    ("Option[Int]", "max item where item != none default 0.5"),
])
def test_preview_rejects_fractional_defaults_for_integer_summaries(tmp_path, frontends, item_type, expression):
    source = tmp_path / "default.bee"
    source.write_text(
        f"let rows: List[{item_type}] = read_json(read_input())\n"
        f"let report = summarize item in rows {{ selected: {expression} }}\n",
        encoding="utf-8",
    )
    for cmd in frontends:
        rejected = invoke(cmd, source, "check")
        assert rejected.returncode == 1 and "E_TYPE" in rejected.stderr, rejected


def test_preview_preserves_float_defaults_and_checks_dynamic_rows_after_filter(tmp_path, frontends):
    source = tmp_path / "report.bee"
    source.write_text(
        """record Row { selected: Any, amount: Any }
let rows: List[Row] = read_json(read_input())
let report = summarize row in rows {
    selected: count where row.selected
    lowest: min row.amount where row.selected default -1
    highest: max row.amount where row.selected default 0
    net: sum row.amount where row.selected
}
let empty = summarize value in [2.0] {
    lower: min value where false default -0
    upper: max value where false default 9007199254740993
    signed: min value where false default -0.0
}
print write_typed_json(report)
print write_typed_json(empty)
""",
        encoding="utf-8",
    )
    cases = [
        ('[{"selected":false,"amount":"unused"}]', '{"selected": 0, "lowest": -1, "highest": 0, "net": 0}'),
        ('[{"selected":true,"amount":-2}]', '{"selected": 1, "lowest": -2, "highest": -2, "net": -2}'),
        ('[{"selected":true,"amount":1.5}]', None),
        ('[{"selected":1,"amount":2}]', None),
    ]

    def check(cmd, native):
        for data, expected in cases:
            result = subprocess.run(cmd, input=data, capture_output=True, text=True, timeout=30)
            if expected is None:
                assert result.returncode == 1 and not result.stdout, result
                if native:
                    assert "E_TYPE:" in result.stderr, result
            else:
                assert result.returncode == 0 and not result.stderr, result
                assert result.stdout.splitlines() == [
                    expected, '{"lower": 0.0, "upper": 9007199254740992.0, "signed": -0.0}',
                ], result

    archives = []
    for i, cmd in enumerate(frontends):
        check([*cmd, "run", source, "--edition", PREVIEW], native=i == 1)
        path = tmp_path / f"report-{i}.hive"
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", path)
        assert not built.returncode, built
        archives.append(path)
    source.unlink()
    for path in archives:
        check([*frontends[1], "run", path], native=True)
