"""Reproduce the registered comparison with local, offline builds."""
import argparse
import json
import math
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB))
from measure import archive, digest, ROOT, FLAGS

REV = "628d879f5d884a0b9cd986594250a4cd321f06bc"
INLINE = "c8e67d3c63572b6c20d3d0401f03b66fcad2497b"
SEED = 20261215


def ordered(programs):
    rng = random.Random(SEED)
    yield list(programs)
    for _ in range(8):
        arms = list(programs)
        rng.shuffle(arms)
        for offset in range(4):
            yield arms[offset:] + arms[:offset]


def build(root, revision):
    archive(ROOT, revision, root, "b_lang/nativevm")
    compiler = root / "bvm"
    subprocess.run(["go", "build", *FLAGS, "-o", compiler, "."],
                   cwd=root / "b_lang/nativevm", check=True)
    subprocess.run([compiler, "build", "warehouse.bee", "--edition", "0.38",
                    "-o", root / "bee"], cwd=LAB, check=True)
    path, key = ((HERE / "linux-c8e67d3c.json", "inline") if revision == INLINE else
                 (LAB / "results/628d879f.json", "candidate"))
    original = json.loads(path.read_text())
    if digest((root / "bee").read_bytes()) != original["binaries"][key]["warehouse"]:
        raise ValueError("Different warehouse binary")
    subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-o",
                    root / "go", HERE / "roundtrip.go"], check=True)
    subprocess.run(["cc", LAB / "peak.c", "-o", root / "peak"], check=True)
    for name, ext in [("python3", "py"), ("node", "cjs")]:
        exe = Path(shutil.which(name)).resolve()
        target = root / name
        target.write_bytes(f"#!{exe}\n".encode() + (HERE / f"roundtrip.{ext}").read_bytes())
        target.chmod(0o700)
    return {key: digest((root / key).read_bytes()) for key in ["bee", "go", "python3", "node"]}


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate key")
    return result


def normalized(data):
    return json.dumps(json.loads(data, object_pairs_hook=unique), sort_keys=True, allow_nan=False)


def sample(root, name, src, dst, expected):
    src.seek(0)
    dst.seek(0)
    dst.truncate()
    start = time.perf_counter_ns()
    try:
        job = subprocess.run([root / "peak", root / name], stdin=src, stdout=dst,
                             stderr=subprocess.PIPE, timeout=30)
    except subprocess.TimeoutExpired:
        return dict(arm=name, valid=False, timeout=True)
    elapsed = time.perf_counter_ns() - start
    dst.seek(0)
    output = dst.read()
    err, _, rss = job.stderr.rpartition(b"\nRSS ")
    try:
        valid = (job.returncode == 0 and not err and int(rss) > 0 and
                 output.endswith(b"\n") and output.count(b"\n") == 1 and
                 normalized(output) == expected)
    except (ValueError, UnicodeError):
        valid = False
    return dict(arm=name, ns=elapsed, kib=int(rss) if rss.strip().isdigit() else None,
                bytes=len(output), sha256=digest(output), valid=valid, code=job.returncode,
                stderr=err.decode(errors="replace")[:200])


def run(root, report):
    programs = report["binaries"] = build(root, report["bee"])
    data = json.dumps({"bins": [{"Å": {"in": i, "out": -i}, str(i): {"count": i % 17}}
                                for i in range(5000)]}).encode()
    report["input"] = digest(data)
    if digest(data) != "61205f6e1f112cd9c44afd38905b6ef0db0340e4ab2406371c50a425c3c058e6":
        raise ValueError("Unregistered input")
    expected = normalized(data)
    samples = report["samples"] = []
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(data)
        for block, order in enumerate(ordered(programs)):
            for name in order:
                samples.append(dict(block=block, **sample(root, name, src, dst, expected)))
    if len(samples) != 132 or not all(r["valid"] for r in samples):
        raise ValueError("Incomplete or invalid comparison")
    stats = report["stats"] = {}
    gates = report["gates"] = {}
    times = {}
    for name in programs:
        rows = [r for r in samples if r["block"] and r["arm"] == name]
        times[name] = [r["ns"] for r in rows]
        stats[name] = dict(median_ns=statistics.median(times[name]),
                           p95_ns=sorted(times[name])[math.ceil(len(rows)*0.95)-1],
                           median_kib=statistics.median(r["kib"] for r in rows))
        if name != "bee":
            gates[name] = {k: stats["bee"][k]*10 <= v*9 for k, v in stats[name].items()}
            gates[name]["faster_blocks"] = sum(x < y for x, y in zip(times["bee"], times[name], strict=True))
    print(stats, gates)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--inline", action="store_true", help="use the series 3 reader")
    args = parser.parse_args()
    os.environ.update(CGO_ENABLED="0", GOFLAGS="", GOWORK="off", GOENV="off",
                      GOTOOLCHAIN="local", GOPROXY="off")
    versions = [subprocess.check_output(cmd, text=True).strip()
                for cmd in [["go", "version"], ["python3", "--version"], ["node", "--version"]]]
    if versions != ["go version go1.25.14 linux/amd64", "Python 3.12.16", "v24.24.0"]:
        parser.error("Use the registered toolchains")
    report = dict(versions=versions, platform=platform.platform(), affinity=sorted(os.sched_getaffinity(0)),
                  bee=INLINE if args.inline else REV, seed=SEED, sources={f.name: digest(f.read_bytes()) for f in
                  [Path(__file__), LAB / "peak.c", LAB / "warehouse.bee", *sorted(HERE.glob("roundtrip.*"))]})
    with args.output.open("x") as out, tempfile.TemporaryDirectory() as work:
        try:
            run(Path(work), report)
        finally:
            json.dump(report, out, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
