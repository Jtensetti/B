"""Measure four frozen Queen's Hive workloads. See PLAN.md for the gates."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import runpy
import statistics
import subprocess
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
BROWSER = "96b9c32af1e0c5e665a083ce814eba40c9c1d4be"
BASE = "26aab2a7eae6e48ab71b17f88c6d69058df1fa21"
PIN = "d1deca2fa9d23661400fc7b8a7c1c0e52924102f"
FLAGS = ["-mod=vendor", "-trimpath", "-buildvcs=false"]
REPEATS = 15


def digest(data):
    return hashlib.sha256(data).hexdigest()


def archive(repo, revision, dest, *paths):
    raw = subprocess.check_output(["git", "archive", revision, "--", *paths], cwd=repo)
    with tarfile.open(fileobj=io.BytesIO(raw)) as tree:
        tree.extractall(dest, filter="data")


def fixtures(browser):
    bench = runpy.run_path(str(browser / "tests/bench_layout.py"))
    yield "feed", bench["feed"]()

    def parse(markup):
        doc = bench["Document"]("https://example.test/")
        doc.feed(markup)
        return doc.finish()

    rules = "".join(f".feed > .item{i} {{color: #{i:06x}}}" for i in range(24))
    rows = "".join(f'<p class="item{i%24}"><b>Artikel {i}</b> och en länk <a href="/{i}">Läs</a></p>'
                   for i in range(1000))
    yield "feed1000", parse(f'<style>{rules}</style><main class="feed">{rows}</main>')
    yield "article", parse("<div>" * 25 + "<p><a>word</a></p>" * 1000 + "</div>" * 25)

    grids = ["<style>.grid{display:grid;gap:8px}.grid > .card{color:#ab302c}"
             ".card a{font-weight:bold}</style>"]
    for i in range(100):
        columns = f"{100+i}px 1fr {2+i%3}fr 90px"
        grids.append(f'<section class="grid" style="grid-template-columns:{columns}">')
        for j in range(8):
            grids.append(f'<article class="card"><a href="/{i}/{j}">Kort {i}-{j}</a></article>')
        grids.append("</section>")
    yield "grids", parse("".join(grids))


def build(dest, browser, revision):
    archive(ROOT, revision, dest, "b_lang/nativevm")
    compiler = dest / "bvm"
    subprocess.run(["go", "build", *FLAGS, "-o", compiler, "."],
                   cwd=dest / "b_lang/nativevm", check=True)
    hashes = {"bvm": digest(compiler.read_bytes())}
    for program in ("page", "commands"):
        output = dest / f"hive-{program}"
        subprocess.run([compiler, "build", f"engine/{program}.bee", "--edition", "0.38",
                        "-o", output], cwd=browser, check=True)
        hashes[program] = digest(output.read_bytes())
    return hashes


def sample(binary, source, output):
    source.seek(0)
    output.seek(0)
    output.truncate()
    start = time.perf_counter_ns()
    run = subprocess.run(["/usr/bin/time", "-l", binary], stdin=source, stdout=output,
                         stderr=subprocess.PIPE)
    elapsed = time.perf_counter_ns() - start
    rss = re.search(rb"(\d+)\s+maximum resident set size", run.stderr)
    output.seek(0)
    raw = output.read()
    try:
        commands = json.loads(raw)
        valid = isinstance(commands, list) and bool(commands)
    except ValueError:
        valid = False
    return dict(ns=elapsed, rss_bytes=int(rss[1]) if rss else 0, status=run.returncode,
                valid=valid, sha256=digest(raw))


def summarize(case):
    trials = case["trials"]
    case["identical"] = len({row["sha256"] for row in trials}) == 1
    case["valid"] = all(r["valid"] and r["status"] == 0 and r["rss_bytes"] > 0 for r in trials)
    stats = case["medians"] = {}
    for arm in ("base", "candidate", "pin"):
        rows = [r for r in trials if r["arm"] == arm and r["round"] > 0]
        if len(rows) != REPEATS:
            raise ValueError(f"Incomplete series for {arm}")
        stats[arm] = {k: statistics.median(r[k] for r in rows) for k in ("ns", "rss_bytes")}
    old, new, pin = stats["base"], stats["candidate"], stats["pin"]
    case["speedup"] = old["ns"] / new["ns"]
    rss_limit = 105 if case["name"] == "feed" else 75
    case["gates"] = {
        "time": new["ns"] * 100 <= old["ns"] * 70,
        "rss": new["rss_bytes"] * 100 <= old["rss_bytes"] * rss_limit,
        "pin_time": new["ns"] < pin["ns"],
        "pin_rss": new["rss_bytes"] * 100 <= pin["rss_bytes"] * 105,
    }
    case["passed"] = case["identical"] and case["valid"] and all(case["gates"].values())


def measure(report, root, browser):
    arms = list(report["revisions"])
    for name, model in fixtures(browser):
        data = json.dumps(model).encode()
        case = dict(name=name, nodes=len(model["nodes"]), atoms=len(model["atoms"]),
                    input_sha256=digest(data), trials=[])
        report["cases"].append(case)
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
            source.write(data)
            for turn in range(REPEATS + 1):  # Round zero warms every arm.
                for j in range(len(arms)):
                    arm = arms[(turn+j) % len(arms)]
                    trial = sample(root / arm / "hive-page", source, output)
                    case["trials"].append(dict(round=turn, arm=arm, **trial))
        summarize(case)
        print(json.dumps({k: v for k, v in case.items() if k != "trials"}), flush=True)
    cases = report["cases"]
    speedup = statistics.geometric_mean(c["speedup"] for c in cases)
    report["geomean_speedup"] = speedup
    report["passed"] = len(cases) == 4 and speedup >= 2 and all(c["passed"] for c in cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser_repo", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", default="HEAD")
    args = parser.parse_args()
    candidate = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                         args.candidate + "^{commit}"], cwd=ROOT, text=True).strip()
    os.environ.update(LC_ALL="C", CGO_ENABLED="0", GOFLAGS="", GOWORK="off", GOENV="off",
                      GOTOOLCHAIN="local", GOPROXY="off")
    for key in ("GOGC", "GOMEMLIMIT", "GOMAXPROCS", "GODEBUG", "GOEXPERIMENT", "GOARM64"):
        os.environ.pop(key, None)
    go = subprocess.check_output(["go", "version"], text=True).strip()
    if go != "go version go1.27.4 darwin/arm64" or platform.system() != "Darwin" or platform.machine() != "arm64":
        parser.error("Series 1 requires darwin/arm64 and Go 1.27.4")
    report = dict(browser=BROWSER, revisions=dict(base=BASE, candidate=candidate, pin=PIN),
                  driver_sha256=digest(Path(__file__).read_bytes()), python=platform.python_version(),
                  go=go, flags=FLAGS, cgo=False, macos=platform.mac_ver()[0],
                  cpus=os.cpu_count(), warmups=1, repeats=REPEATS, binaries={}, cases=[], passed=False)
    with args.output.open("x") as result, tempfile.TemporaryDirectory() as temp:
        try:
            root = Path(temp).resolve()
            os.environ.setdefault("GOCACHE", str(root / "go-cache"))
            browser = root / "browser"
            archive(args.browser_repo, BROWSER, browser)
            for arm, revision in report["revisions"].items():
                report["binaries"][arm] = build(root / arm, browser, revision)
            measure(report, root, browser)
        finally:
            json.dump(report, result, indent=2)
            result.write("\n")
    print(f"Geometric mean speedup {report['geomean_speedup']:.4f}x, passed={report['passed']}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
