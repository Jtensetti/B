"""Reproduce the two offline, paired comparisons in INLINE.md."""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB))
from dictionaries import trial
from measure import archive, build, digest

QH = "7a34574ae4cfe31235f698ad9c0f631154ef9d49"
REVS = dict(pin="628d879f5d884a0b9cd986594250a4cd321f06bc", inline="c8e67d3c63572b6c20d3d0401f03b66fcad2497b")


def measured(root, binary, payload):
    rows = []
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(payload)
        for turn in range(33):
            for arm in (REVS if turn % 2 == 0 else reversed(REVS)):
                row = trial(root / "peak", root / arm / binary, src, dst)
                rows.append(dict(arm=arm, turn=turn, **row))
    stats = {}
    for arm in REVS:
        samples = [r for r in rows if r["arm"] == arm and r["turn"]]
        ns = sorted(r["ns"] for r in samples)
        stats[arm] = dict(median_ns=statistics.median(ns), p95_ns=ns[30],
                          median_kib=statistics.median(s["kib"] for s in samples))
    valid = len({r["output"] for r in rows}) == 1 and all(r["valid"] for r in rows)
    limits = [90, 100, 90] if binary == "warehouse" else [105, 105, 105]
    gates = {k: stats["inline"][k]*100 <= limit*stats["pin"][k] for k, limit in
             zip(["median_ns", "p95_ns", "median_kib"], limits, strict=True)}
    print(binary, valid, stats, gates, flush=True)
    return dict(valid=valid, stats=stats, gates=gates, samples=rows)


def run(browser, root, report):
    qh = root / "qh"
    archive(browser, QH, qh, "host", "engine", "tests")
    sys.path.insert(0, str(qh / "host"))
    from document import Document
    tree = ast.parse((qh / "tests/test_responsive_media.py").read_text())
    card = next(ast.literal_eval(n.value) for n in tree.body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "CARD")
    doc = Document("https://example.test/")
    doc.feed(card * 150)
    inputs = dict(warehouse=json.dumps({"bins": [{"Å": {"in": i, "out": -i}, str(i): {"count": i % 17}}
                                                 for i in range(5000)]}).encode())
    inputs["hive-page"] = json.dumps(doc.finish(width=1024)).encode()
    report["inputs"] = {name: digest(raw) for name, raw in inputs.items()}
    if list(report["inputs"].values()) != [
            "61205f6e1f112cd9c44afd38905b6ef0db0340e4ab2406371c50a425c3c058e6",
            "918e9713e06b47890597c4dc569d9fc44d46dfc884e133f1c71c92a4a6764414"]:
        raise ValueError("unexpected input")
    subprocess.run(["cc", LAB/"peak.c", "-o", root/"peak"], check=True)
    for arm, revision in REVS.items():
        dest = root/arm
        hashes = build(dest, qh, revision)
        subprocess.run([dest/"bvm", "build", "warehouse.bee", "--edition", "0.38",
                        "-o", dest/"warehouse"], cwd=LAB, check=True)
        hashes["warehouse"] = digest((dest/"warehouse").read_bytes())
        report["binaries"][arm] = hashes
    report["verification"] = json.loads(subprocess.check_output(
        [sys.executable, LAB/"verify.py", qh, *(root/arm/"hive-page" for arm in REVS)]))
    for name, payload in inputs.items():
        report[name] = measured(root, name, payload)
    bir = root/"warehouse.bir"
    raw = root/"warehouse.json"
    raw.write_bytes(inputs["warehouse"])
    subprocess.run([root/"pin/bvm", "build", "warehouse.bee", "--edition", "0.38", "--target", "bir",
                    "-o", bir], cwd=LAB, check=True)
    report["bir"] = digest(bir.read_bytes())
    allocations = report["allocations"] = {}
    for arm in REVS:
        log = subprocess.check_output(["go", "test", "-mod=vendor", "-run", "^$", "-bench",
                                       "^BenchmarkRuntimeProgram$", "-benchtime=100x"],
                                      env=dict(os.environ, BEE_BENCH_COMB=str(bir), BEE_BENCH_INPUT=str(raw)),
                                      cwd=root/arm/"b_lang/nativevm", text=True)
        print(log, flush=True)
        allocations[arm] = dict(bytes=int(re.search(r"(\d+) B/op", log)[1]),
                                objects=int(re.search(r"(\d+) allocs/op", log)[1]), log=log)
    report["allocation_gates"] = {key: allocations["inline"][key]*4 <= allocations["pin"][key]*3
                                  for key in ["bytes", "objects"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    os.environ.update(CGO_ENABLED="0", GOFLAGS="", GOWORK="off", GOENV="off",
                      GOTOOLCHAIN="local", GOPROXY="off")
    version = subprocess.check_output(["go", "version"], text=True).strip()
    if version != "go version go1.25.14 linux/amd64":
        parser.error("requires Go 1.25.14 linux/amd64")
    report = dict(go=version, revisions=REVS, browser=QH, binaries={}, script=digest(Path(__file__).read_bytes()))
    with args.output.open("x") as output, tempfile.TemporaryDirectory() as work:
        try:
            run(args.browser.resolve(), Path(work).resolve(), report)
        finally:
            json.dump(report, output, indent=2)
            output.write("\n")
