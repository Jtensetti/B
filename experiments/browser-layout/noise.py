"""Measure A/B beside an A/A control on the same frozen QH inputs."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time


GC_CLOCK = re.compile(rb": ([0-9.]+)\+([0-9.]+)\+([0-9.]+) ms clock")


def change(value, reference):
    return round((value / reference - 1) * 100, 3) if reference else None


def summarize(samples, arms, size, blocks):
    result = []
    for block in range(blocks):
        first = block * size + 1
        stats = {}
        for arm in arms:
            rows = [r for r in samples if r["arm"] == arm and first <= r["round"] < first + size]
            times = sorted(r["ns"] for r in rows)
            if len(rows) != size:
                raise ValueError(f"incomplete block {block + 1} for {arm}")
            stats[arm] = {
                "median_ns": statistics.median(times),
                "p95_ns": times[math.ceil(.95 * size) - 1],
                "median_kib": statistics.median(r["kib"] for r in rows),
            }
        candidate, control, baseline = stats["candidate"], stats["control"], stats["baseline"]
        result.append({
            "block": block + 1,
            "stats": stats,
            "aa_percent": {key: change(candidate[key], control[key]) for key in candidate},
            "ab_percent": {key: change(candidate[key], baseline[key]) for key in candidate},
        })
    return result


def parse_gctrace(stderr):
    phases = []
    unparsed = 0
    for line in stderr.splitlines():
        match = GC_CLOCK.search(line)
        if match:
            phases.append(sum(float(value) for value in match.groups()))
        elif line.strip():
            unparsed += 1
    return {
        "collections": len(phases),
        "clock_ms": round(sum(phases), 6),
        "unparsed_lines": unparsed,
    }


def gc_trial(binary, data, digest):
    env = os.environ.copy()
    env["GODEBUG"] = "gctrace=1"
    start = time.perf_counter_ns()
    run = subprocess.run([binary], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env, timeout=30)
    trace = parse_gctrace(run.stderr)
    return {
        "ns": time.perf_counter_ns() - start,
        "code": run.returncode,
        "output": digest(run.stdout),
        "stderr": digest(run.stderr),
        **trace,
    }


def gc_diagnostics(binary, data, expected, count, digest):
    gc_trial(binary, data, digest)  # Separate warmup; never enters the report.
    samples = [gc_trial(binary, data, digest) for _ in range(count)]
    valid = all(row["code"] == 0 and row["output"] == expected and row["collections"] > 0
                and row["unparsed_lines"] == 0 for row in samples)
    wall = [row["ns"] for row in samples]
    clock = [row["clock_ms"] for row in samples]
    correlation = None
    if len(samples) > 1 and len(set(wall)) > 1 and len(set(clock)) > 1:
        correlation = round(statistics.correlation(wall, clock), 6)
    cohort = min(5, max(1, len(samples) // 2))
    ordered = sorted(samples, key=lambda row: row["ns"])
    summary = {}
    for label, rows in (("fast", ordered[:cohort]), ("slow", ordered[-cohort:])):
        summary[label] = {
            "median_ns": statistics.median(row["ns"] for row in rows),
            "median_gc_clock_ms": statistics.median(row["clock_ms"] for row in rows),
            "median_collections": statistics.median(row["collections"] for row in rows),
        }
    return {"valid": valid, "wall_gc_correlation": correlation, "summary": summary,
            "samples": samples}


def compare(peak, binaries, name, model, size, blocks, gc_samples=0):
    from dictionaries import trial
    from measure import digest

    data = json.dumps(model).encode()
    arms = ["baseline", "candidate", "control"]
    samples = []
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(data)
        for turn in range(size * blocks + 1):
            order = arms[turn % len(arms):] + arms[:turn % len(arms)]
            for arm in order:
                row = trial(peak, binaries[arm], src, dst)
                samples.append({"arm": arm, "round": turn, **row})
    valid = all(r["valid"] and r["kib"] > 0 for r in samples) and len({r["output"] for r in samples}) == 1
    result = {
        "name": name,
        "input": digest(data),
        "valid": valid,
        "blocks": summarize(samples, arms, size, blocks),
        "samples": samples,
    }
    if gc_samples:
        result["diagnostics"] = {"gc": gc_diagnostics(
            binaries["candidate"], data, samples[0]["output"], gc_samples, digest)}
    return result


def main():
    from dictionaries import HERE
    from measure import digest, fixtures

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--blocks", type=int, default=3)
    parser.add_argument("--size", type=int, default=21)
    parser.add_argument("--gc-samples", type=int, default=0)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("peak.c reports KiB on Linux")
    if args.blocks < 1 or args.size < 1 or args.gc_samples < 0:
        parser.error("blocks and size must be positive; gc-samples cannot be negative")
    binaries = {
        "baseline": args.baseline.resolve(),
        "candidate": args.candidate.resolve(),
        "control": args.candidate.resolve(),
    }
    for binary in set(binaries.values()):
        if not binary.is_file():
            parser.error(f"missing engine: {binary}")
    with args.output.open("x") as out, tempfile.TemporaryDirectory() as temp:
        peak = Path(temp) / "peak"
        subprocess.run(["cc", HERE / "peak.c", "-o", peak], check=True)
        cases = []
        for name, model in fixtures(args.browser):
            case = compare(peak, binaries, name, model, args.size, args.blocks, args.gc_samples)
            cases.append(case)
            print(name, case["blocks"], case["valid"], flush=True)
        report = {
            "browser": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.browser,
                                               text=True).strip(),
            "blocks": args.blocks,
            "size": args.size,
            "gc_samples": args.gc_samples,
            "binaries": {arm: {"path": str(path), "sha256": digest(path.read_bytes())}
                         for arm, path in binaries.items()},
            "sources": {name: digest((HERE / name).read_bytes())
                        for name in ("noise.py", "measure.py", "dictionaries.py", "peak.c")},
            "cases": cases,
        }
        json.dump(report, out, indent=2)
        out.write("\n")
    return 0 if all(case["valid"] for case in cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
