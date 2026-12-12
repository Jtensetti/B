"""Declared record and variant boundaries convert without changing their source."""
from test_rounding_preview import frontends, invoke


def test_nested_record_conversions_and_raw_aliases(tmp_path, frontends):
    src = tmp_path / "reading.bee"
    src.write_text("""record Sample { value: Float }
record Batch { first: Sample, rows: List[Sample] }
fn make(n: Int) -> Sample = Sample(keep_between(n, 0, 10.0))
let item = Sample(keep_between(3, 0, 10.0))
let raw = Batch(item, [item, Sample(5.5)])
let copy: Batch = raw
let nested: List[Batch] = [raw]
print write_typed_json(raw)
print write_typed_json(copy)
print write_typed_json(nested)
print item.value
print make(4).value
print raw.first.value
""")
    raw = '{"first": {"value": 3}, "rows": [{"value": 3}, {"value": 5.5}]}'
    copy = '{"first": {"value": 3.0}, "rows": [{"value": 3.0}, {"value": 5.5}]}'
    expected = f"{raw}\n{copy}\n[{copy}]\n3\n4.0\n3\n"
    for cli in frontends:
        run = invoke(cli, src, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run


def test_variants_guard_only_active_arguments_at_an_annotation(tmp_path, frontends):
    src = tmp_path / "variant.bee"
    src.write_text("""enum Shape { Other, Pair(Float, Float) }
let raw = Shape.Pair(keep_between(2, 0, 5.0), 5.0)
let checked: Shape = raw
let empty: Shape = Shape.Other
print match raw { Shape.Pair(a,b) => [a,b], _ => [] }
print match checked { Shape.Pair(a,b) => [a,b], _ => [] }
print match empty { Shape.Pair(a,b) => [a,b], _ => [] }
""")
    for cli in frontends:
        run = invoke(cli, src, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, "[2, 5.0]\n[2.0, 5.0]\n[]\n", ""), run
