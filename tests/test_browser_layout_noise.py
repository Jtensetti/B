import importlib.util
from pathlib import Path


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
