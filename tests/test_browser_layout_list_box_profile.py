import importlib.util
from pathlib import Path


HERE = Path(__file__).resolve().parents[1] / "experiments" / "browser-layout"
spec = importlib.util.spec_from_file_location("browser_layout_list_box", HERE / "list_box_profile.py")
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)


def test_list_box_inputs_are_locked_and_separate_payload_from_list_count():
    cases = profile.locked_cases()
    assert set(cases) == {
        "nested", "empty", "flat", "nested_late_type", "flat_late_type"
    }
    assert cases["nested"]["data"].count(b"[0]") == profile.ITEMS
    assert cases["empty"]["data"].count(b"[]") == profile.ITEMS
    assert cases["flat"]["data"].count(b"0") == profile.ITEMS
    assert cases["nested"]["nonempty_lists"] == profile.ITEMS + 1
    assert cases["empty"]["nonempty_lists"] == 1
    for name, case in cases.items():
        size, sha = profile.LOCKS[name]
        assert len(case["data"]) == size
        assert profile.digest(case["data"]) == sha


def test_list_box_timing_gates_keep_each_block_loss():
    blocks = [
        {"block": 1,
         "stats": {"baseline": {"median_ns": 100, "p95_ns": 120, "median_kib": 1000},
                   "candidate": {"median_ns": 90, "p95_ns": 130, "median_kib": 1060},
                   "control": {"median_ns": 91, "p95_ns": 129, "median_kib": 1050}},
         "ab_percent": {"median_ns": -10, "p95_ns": 8.333, "median_kib": 6}},
        {"block": 2,
         "stats": {"baseline": {"median_ns": 100, "p95_ns": 120, "median_kib": 1000},
                   "candidate": {"median_ns": 101, "p95_ns": 119, "median_kib": 1049},
                   "control": {"median_ns": 100, "p95_ns": 118, "median_kib": 1048}},
         "ab_percent": {"median_ns": 1, "p95_ns": -0.833, "median_kib": 4.9}},
    ]
    losses = profile.timing_gates(blocks)
    assert losses == [
        {"block": 1, "metric": "p95_ns", "change_percent": 8.333},
        {"block": 1, "metric": "median_kib", "change_percent": 6},
        {"block": 2, "metric": "median_ns", "change_percent": 1},
    ]
    assert blocks[0]["gates"] == {
        "median_ns": True, "p95_ns": False, "median_kib": False
    }


def test_list_box_allocation_gates_keep_median_and_tail_losses():
    baseline = {"stats": {
        "bytes_per_op": {"median": 1000, "p95": 1100},
        "allocations_per_op": {"median": 100, "p95": 101},
    }}
    candidate = {"stats": {
        "bytes_per_op": {"median": 999, "p95": 1101},
        "allocations_per_op": {"median": 102, "p95": 100},
    }}
    losses = profile.allocation_gates(baseline, candidate)
    assert [(row["metric"], row["statistic"]) for row in losses] == [
        ("bytes_per_op", "p95"), ("allocations_per_op", "median")
    ]


def test_nested_box_gate_requires_half_while_empty_only_forbids_growth():
    assert profile.box_gate("nested", 4097, 2048)["passed"]
    missed = profile.box_gate("nested", 4097, 2049)
    assert not missed["passed"]
    assert missed["limit"] == 2048.5
    assert missed["change_percent"] == -49.988
    assert profile.box_gate("empty", 1, 1)["passed"]
    assert not profile.box_gate("empty", 1, 2)["passed"]


def test_list_box_profile_counts_decoder_boxes_and_accepts_zero():
    base = """Total: 5000
ROUTINE ======================== b-lang/bvm.(*machine).scanTypedJSONDocument
         .         20     26:\tplan := m.documentPlan(typ, 16, &budget)
         .       4500     32:\tv, ok := p.read(plan)
ROUTINE ======================== b-lang/bvm.(*documentCursor).read
      4097       4097    164:\treturn items, true
"""
    assert profile.parse_list_box_profile(base) == {
        "total_objects": 5000,
        "decoder_objects": 4520,
        "schema_objects": 20,
        "return_box_objects": 4097,
    }
    without_boxes = base.replace("      4097       4097", "         .          .")
    assert profile.parse_list_box_profile(without_boxes)["return_box_objects"] == 0


def test_list_box_profile_rejects_missing_or_overlapping_decoder_counts():
    missing = """Total: 10
         .          1     26:\tplan := m.documentPlan(typ, 16, &budget)
"""
    try:
        profile.parse_list_box_profile(missing)
    except ValueError as error:
        assert "root" in str(error)
    else:
        raise AssertionError("profile without the root read was accepted")

    overlapping = """Total: 10
         .          1     26:\tplan := m.documentPlan(typ, 16, &budget)
         .          2     32:\tv, ok := p.read(plan)
         4          4    164:\treturn items, true
"""
    try:
        profile.parse_list_box_profile(overlapping)
    except ValueError as error:
        assert "exceed" in str(error)
    else:
        raise AssertionError("overlapping list boxes were accepted")
