"""Measure the same npm-only calculation in two Hive execution models."""
import argparse
import json
from pathlib import Path
import random
import statistics
import subprocess
import tempfile
from time import perf_counter_ns
from zipfile import ZipFile

from paired_launch import archive_digest, isolated_env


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


def compare(engine, archives, expected, pairs):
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

        def run(archive, cache):
            start = perf_counter_ns()
            result = subprocess.run([engine, "run", archive], cwd=root,
                                    env=isolated_env(root, cache), capture_output=True,
                                    check=True, text=True, timeout=60)
            elapsed = (perf_counter_ns() - start) / 1e6
            if result.stdout.strip() != expected or result.stderr:
                raise RuntimeError(f"Unexpected result from {archive.name}: {result.stdout!r} {result.stderr!r}")
            return elapsed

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
                    sample[name] = run(archives[name], cache)
                timings[group].append(sample)

    if digests != {name: archive_digest(path) for name, path in archives.items()}:
        raise RuntimeError("Archive changed during the comparison")
    return {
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
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be at least 1")
    print(json.dumps(compare(args.engine, {"hosted": args.hosted, "node": args.node},
                             args.expected, args.pairs), indent=2))
