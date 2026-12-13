"""Measure full CLI latency on one unchanged compiler source. Run from a full clone."""
import argparse
import hashlib
import json
import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


BEFORE = "37b643c6a5f6c25dc097bec8c67e0cd8f4e36326"
AFTER = "14dfdf599fa155e54f455771422a76addfc22aa7"
ROOT = Path(__file__).resolve().parents[2]


def at(commit):
    return subprocess.check_output(["git", "show", commit + ":bootstrap/compiler.bee"], cwd=ROOT)


def compare(engine, root):
    def run(*args, stdin=b""):
        proc = subprocess.run([engine, *args], input=stdin, cwd=root,
                              timeout=60, capture_output=True, check=True)
        if proc.stderr:
            raise RuntimeError(proc.stderr)
        return proc.stdout

    def seed(name):
        return run("build", name, "--edition", "0.39-preview", "--target", "comb")

    source = at(AFTER)
    (root / "input.bee").write_bytes(source)
    expected = seed("input.bee")
    for label, commit in (("before", BEFORE), ("after", AFTER)):
        (root / "stage.bee").write_bytes(at(commit))
        (root / (label + ".comb")).write_bytes(seed("stage.bee"))

    results = {name: [] for name in ("seed", "before", "after")}
    for iteration in range(18):
        # Rotate all positions equally, including one warmup in each position.
        order = list(results)
        n = iteration % len(order)
        for label in order[n:] + order[:n]:
            start = time.perf_counter_ns()
            output = seed("input.bee") if label == "seed" else run("run", label + ".comb", stdin=source)
            elapsed = time.perf_counter_ns() - start
            if output != expected:
                raise ValueError(f"{label} changed the output on round {iteration}")
            if iteration >= 3:
                results[label].append(elapsed / 1e6)
    return dict(system=platform.system(), machine=platform.machine(),
                before=BEFORE, after=AFTER, source_sha256=hashlib.sha256(source).hexdigest(),
                engine_sha256=hashlib.sha256(engine.read_bytes()).hexdigest(),
                output_sha256=hashlib.sha256(expected).hexdigest(),
                median_ms={key: statistics.median(values) for key, values in results.items()},
                samples_ms=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    with tempfile.TemporaryDirectory() as work:
        print(json.dumps(compare(parser.parse_args().engine.resolve(strict=True), Path(work)), indent=2))
