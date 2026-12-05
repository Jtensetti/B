"""Sort exact ranks in a sealed Bee delivery without changing the source order."""
import json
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
