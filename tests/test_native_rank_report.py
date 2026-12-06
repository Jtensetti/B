"""Sort exact ranks in a sealed Bee delivery without changing the source order."""
import json
import math
import subprocess

from b_lang import native


def test_native_rank_report_keeps_large_identifiers_and_order_offline(tmp_path):
    bvm = native.engine()
    source = tmp_path / "ranks.bee"
    source.write_text(
        """let input: List[Int] = read_json(read_input())
let ordered = line_up(input)
print write_typed_json(ordered)
print write_typed_json(input)
print write_typed_json(line_up(["å", "a", "", "日本", "Å"]))
""",
        encoding="utf-8",
    )
    archive = tmp_path / "report.hive"
    subprocess.run([bvm, "build", source, "--edition", "0.38", "--target", "hive", "-o", archive],
                   check=True, capture_output=True, timeout=30)
    source.unlink()
    ranks = [9007199254740993, 9007199254740992, -(1 << 100), 0, (1 << 100), 0, -17]
    result = subprocess.run([bvm, "run", archive], input=json.dumps(ranks), text=True, capture_output=True,
                            timeout=30, check=True)
    got = list(map(json.loads, result.stdout.splitlines()))
    assert not result.stderr and got == [sorted(ranks), ranks, ["", "a", "Å", "å", "日本"]]


def test_native_float_latency_report_preserves_signed_zero_offline(tmp_path):
    bvm = native.engine()
    source = tmp_path / "latency.bee"
    source.write_text(
        """let input: List[Float] = read_json(read_input())
let ordered = line_up(input)
print write_typed_json(ordered)
print write_typed_json(input)
""",
        encoding="utf-8",
    )
    archives = []
    for edition in ("0.38", "0.39-preview"):
        archive = tmp_path / f"report-{edition}.hive"
        subprocess.run([bvm, "build", source, "--edition", edition, "--target", "hive", "-o", archive],
                       check=True, capture_output=True, timeout=30)
        archives.append(archive)
    source.unlink()
    ranks = [0.0, -0.0, 0.125, -0.125, -0.0, 0.0, 4.0, -5.0]
    for archive in archives:
        result = subprocess.run([bvm, "run", archive], input=json.dumps(ranks), text=True, capture_output=True,
                                timeout=30, check=True)
        got = list(map(json.loads, result.stdout.splitlines()))
        expected = [sorted(ranks), ranks]
        assert not result.stderr and got == expected
        for actual, wanted in zip(got, expected):
            assert [math.copysign(1, x) for x in actual] == [math.copysign(1, x) for x in wanted]
