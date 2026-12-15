"""Measure the same npm-only calculation in two Hive execution models."""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import tempfile
from time import perf_counter_ns
from zipfile import ZipFile

from paired_launch import archive_digest, cold_phases, isolated_env


def dependency_hashes(archive):
    with ZipFile(archive) as packed:
        target, = json.loads(packed.read("bpack.json"))["targets"]
    files = target["files"]
    dependencies = {row["path"]: row["sha256"] for row in files
                    if row["path"].startswith("node/bin/") or "/node_modules/" in row["path"]}
    if not any(path.startswith("node/bin/") for path in dependencies) or not any(
        "/node_modules/" in path for path in dependencies
    ):
        raise RuntimeError("The probe requires a sealed Node executable and an npm graph")
    return dependencies, any(row["path"].startswith("python/") for row in files)


def split_cold_completion(stderr, elapsed_ms, *, windows):
    # Keep launch bookkeeping and time outside the Go trace distinct.
    if any(not line.startswith(b"BEE_HIVE_TIMING\t") for line in stderr.splitlines()):
        raise RuntimeError(f"Unexpected program stderr: {stderr!r}")
    phases = cold_phases(stderr, elapsed_ms, child_started=windows)
    return {
        "archive_and_manifest_ms": phases["archive_open"] + phases["manifest_check"],
        "cache_materialization_ms": sum(phases[key] for key in (
            "cache_stage", "cache_plan", "cache_payloads", "cache_publish",
        )),
        "payload_extraction_ms": phases["cache_payloads"],
        "launch_through_handoff_ms": phases["launch_record"] + phases["launch_handoff"],
        "windows_process_start_ms": phases.get("child_started"),
        "outside_engine_trace_ms": phases["outside_trace_ms"],
    }


def compare(engine, archives, expected, pairs, *, trace_cold=False):
    engine = engine.resolve(strict=True)
    archives = {name: path.resolve(strict=True) for name, path in archives.items()}
    digests = {name: archive_digest(path) for name, path in archives.items()}
    old_dependencies, old_has_python = dependency_hashes(archives["hosted"])
    new_dependencies, new_has_python = dependency_hashes(archives["node"])
    if old_dependencies != new_dependencies or not old_has_python or new_has_python:
        raise RuntimeError("Expected identical Node/npm bytes and Python only in the hosted control")
    timings = {"cold": [], "warm": []}
    rng = random.Random(20261204)
    with tempfile.TemporaryDirectory(prefix="bee-node-only-probe-") as directory:
        root = Path(directory)

        def run(archive, cache, *, trace=False):
            env = isolated_env(root, cache)
            if trace:
                env["BEE_HIVE_TIMING"] = "1"
            start = perf_counter_ns()
            result = subprocess.run([engine, "run", archive], cwd=root, env=env,
                                    capture_output=True, check=True, timeout=60)
            elapsed = (perf_counter_ns() - start) / 1e6
            output = result.stdout.decode("utf-8").replace("\r\n", "\n").strip()
            if output != expected or (result.stderr and not trace):
                raise RuntimeError(f"Unexpected result from {archive.name}: {result.stdout!r} {result.stderr!r}")
            return elapsed, split_cold_completion(result.stderr, elapsed, windows=os.name == "nt") if trace else None

        # Create one independently warmed cache per arm and use separate fresh
        # caches for the cold group. Interleave both the arm and group order.
        for name, archive in archives.items():
            run(archive, root / f"{name}-warm")
        for i in range(pairs):
            groups = list(timings)
            rng.shuffle(groups)
            for group in groups:
                order = list(archives)
                rng.shuffle(order)
                sample = {"order": order}
                for name in order:
                    cache = root / f"{name}-{'warm' if group == 'warm' else i}"
                    elapsed, phases = run(archives[name], cache, trace=trace_cold and group == "cold")
                    sample[name] = elapsed
                    if phases is not None:
                        sample.setdefault("phases_ms", {})[name] = phases
                timings[group].append(sample)

    if digests != {name: archive_digest(path) for name, path in archives.items()}:
        raise RuntimeError("Archive changed during the comparison")
    split = {}
    if trace_cold:
        split["cold_phase_medians_ms"] = {
            name: {key: (statistics.median(row["phases_ms"][name][key] for row in timings["cold"])
                         if value is not None else None)
                   for key, value in timings["cold"][0]["phases_ms"][name].items()}
            for name in archives
        }
    return {
        **split,
        "archives": {name: {"sha256": digests[name], "bytes": path.stat().st_size}
                     for name, path in archives.items()},
        "medians_ms": {group: {
            **{name: statistics.median(row[name] for row in samples) for name in archives},
            "paired_hosted_minus_node": statistics.median(
                row["hosted"] - row["node"] for row in samples),
        } for group, samples in timings.items()},
        "samples": timings,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "hosted", "node"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--expected", required=True)
    parser.add_argument("--pairs", type=int, default=9)
    parser.add_argument("--trace-cold", action="store_true", help="Split cold completion into Hive phases and an outside residual")
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be at least 1")
    print(json.dumps(compare(args.engine, {"hosted": args.hosted, "node": args.node},
                             args.expected, args.pairs, trace_cold=args.trace_cold), indent=2))
