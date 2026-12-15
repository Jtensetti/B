"""Linux replication with typed dictionaries. See DICTIONARIES.md."""
import argparse
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import time

from measure import ROOT, archive, build, digest, fixtures

HERE = Path(__file__).resolve().parent
QH = "ce935ab6f1475e2d984ebfa969361c562a0984a6"
ARMS = {"pin": "01813963b384b96652f0e5cf07e6346c2614b17c",
        "main": "3902a7fe3c38111421e149b3e916a9a7dea5cc6d"}
N = 21


def trial(peak, binary, src, dst):
    src.seek(0)
    dst.seek(0)
    dst.truncate()
    start = time.perf_counter_ns()
    run = subprocess.run([peak, binary], stdin=src, stdout=dst, stderr=subprocess.PIPE, timeout=30)
    elapsed = time.perf_counter_ns() - start
    stderr, _, rss = run.stderr.rpartition(b"\nRSS ")
    dst.seek(0)
    data = dst.read()
    return dict(ns=elapsed, kib=int(rss), code=run.returncode, stderr=digest(stderr),
                output=digest(data), valid=not stderr and run.returncode == 0 and bool(data))


def compare(root, revisions, name, model):
    binary = "warehouse" if name == "warehouse" else "hive-page"
    data = json.dumps(model).encode()
    samples = []
    arms = list(revisions)
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(data)
        for turn in range(N+1):
            for j in range(len(arms)):
                arm = arms[(turn+j) % len(arms)]
                row = trial(root / "peak", root / arm / binary, src, dst)
                if name == "warehouse":
                    dst.seek(0)
                    row["valid"] &= json.load(dst) == model
                samples.append(dict(arm=arm, round=turn, **row))
    stats = {}
    for arm in arms:
        rows = [r for r in samples if r["arm"] == arm and r["round"]]
        times = sorted(r["ns"] for r in rows)
        stats[arm] = dict(ns=statistics.median(times), p95=times[math.ceil(.95*N)-1],
                          kib=statistics.median(r["kib"] for r in rows))
    new = stats["candidate"]
    gates = {arm: dict(time=new["ns"]*10 <= old["ns"]*9, tail=new["p95"] <= old["p95"],
                       memory=new["kib"]*100 <= old["kib"]*105) for arm, old in stats.items()
             if arm != "candidate"}
    valid = all(r["valid"] for r in samples) and len({r["output"] for r in samples}) == 1
    print(name, stats, gates, valid, flush=True)
    return dict(name=name, input=digest(data), stats=stats, valid=valid, gates=gates, samples=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", default="HEAD")
    args = parser.parse_args()
    os.environ.update(CGO_ENABLED="0", GOFLAGS="", GOWORK="off", GOENV="off",
                      GOTOOLCHAIN="local", GOPROXY="off")
    go = subprocess.check_output(["go", "version"], text=True).strip()
    if go != "go version go1.25.14 linux/amd64":
        parser.error("series 2 needs Go 1.25.14 linux/amd64")
    rev = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate+"^{commit}"], cwd=ROOT, text=True).strip()
    revisions = dict(**ARMS, candidate=rev)
    report = dict(go=go, python=platform.python_version(), browser=QH, revisions=revisions,
                  sources={f: digest((HERE/f).read_bytes()) for f in
                           ["measure.py", "verify.py", "dictionaries.py", "warehouse.bee", "peak.c"]},
                  binaries={}, cases=[])
    with args.output.open("x") as out, tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        browser = root / "qh"
        try:
            archive(args.browser, QH, browser, "engine", "host", "tests")
            subprocess.run(["cc", HERE/"peak.c", "-o", root/"peak"], check=True)
            for arm, revision in revisions.items():
                dest = root/arm
                binaries = build(dest, browser, revision)
                subprocess.run([dest/"bvm", "build", "warehouse.bee", "--edition", "0.38",
                                "-o", dest/"warehouse"], cwd=HERE, check=True)
                binaries["warehouse"] = digest((dest/"warehouse").read_bytes())
                report["binaries"][arm] = binaries
            paths = [root/arm/"hive-page" for arm in revisions]
            report["verification"] = json.loads(subprocess.check_output(
                ["python3", HERE/"verify.py", browser, *paths]))
            for name, model in fixtures(browser):
                report["cases"].append(compare(root, revisions, name, model))
            batch = {"bins": [{"Å": {"in": i, "out": -i}, str(i): {"count": i%17}}
                              for i in range(5000)]}
            report["cases"].append(compare(root, revisions, "warehouse", batch))
        finally:
            json.dump(report, out, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
