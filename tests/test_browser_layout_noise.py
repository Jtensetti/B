import importlib.util
from pathlib import Path
from unittest.mock import patch


HERE = Path(__file__).resolve().parents[1] / "experiments" / "browser-layout"
spec = importlib.util.spec_from_file_location("browser_layout_noise", HERE / "noise.py")
noise = importlib.util.module_from_spec(spec)
spec.loader.exec_module(noise)


def test_noise_blocks_keep_tail_and_memory_separate():
    samples = []
    values = {
        "baseline": [(10, 100), (20, 200), (90, 300), (40, 400), (50, 500), (60, 600)],
        "candidate": [(8, 90), (18, 180), (99, 270), (35, 360), (45, 450), (55, 540)],
        "control": [(9, 90), (19, 180), (89, 270), (36, 360), (46, 450), (56, 540)],
    }
    for arm, rows in values.items():
        samples.extend({"arm": arm, "round": i + 1, "ns": ns, "kib": kib}
                       for i, (ns, kib) in enumerate(rows))
    blocks = noise.summarize(samples, list(values), 3, 2)
    assert blocks[0]["stats"]["candidate"] == {
        "median_ns": 18,
        "p95_ns": 99,
        "median_kib": 180,
    }
    assert blocks[1]["stats"]["candidate"]["p95_ns"] == 55
    assert blocks[0]["aa_percent"]["median_kib"] == 0
    assert blocks[0]["ab_percent"]["median_ns"] == -10
    assert noise.change(10, 0) is None


def test_gctrace_parser_keeps_only_fixed_metrics():
    trace = (b"gc 1 @0.01s 1%: 0.1+1.2+0.3 ms clock, private details\n"
             b"gc 2 @0.02s 2%: 0.2+2.3+0.4 ms clock, more private details\n")
    assert noise.parse_gctrace(trace) == {
        "collections": 2,
        "clock_ms": 4.5,
        "unparsed_lines": 0,
    }
    assert noise.parse_gctrace(trace + b"unexpected private error\n")["unparsed_lines"] == 1


def test_gc_diagnostics_are_separate_and_keep_the_warmup_out():
    rows = [
        {"ns": 999, "code": 0, "output": "same", "stderr": "warmup",
         "collections": 1, "clock_ms": 99.0, "unparsed_lines": 0},
        {"ns": 10, "code": 0, "output": "same", "stderr": "a",
         "collections": 2, "clock_ms": 1.0, "unparsed_lines": 0},
        {"ns": 20, "code": 0, "output": "same", "stderr": "b",
         "collections": 2, "clock_ms": 2.0, "unparsed_lines": 0},
        {"ns": 30, "code": 0, "output": "same", "stderr": "c",
         "collections": 3, "clock_ms": 3.0, "unparsed_lines": 0},
    ]
    with patch.object(noise, "gc_trial", side_effect=rows) as run:
        result = noise.gc_diagnostics("engine", b"input", "same", 3, lambda value: value)
    assert run.call_count == 4
    assert result["valid"]
    assert result["wall_gc_correlation"] == 1.0
    assert [row["ns"] for row in result["samples"]] == [10, 20, 30]
    assert result["summary"]["fast"]["median_ns"] == 10
    assert result["summary"]["slow"]["median_ns"] == 30
