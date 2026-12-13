"""Go program vs separate workers vs direct links. Time complete launches."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from hashlib import sha256
from itertools import permutations
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from go_collections import FIXTURES, ROOT, cases
from go_hive_size import answers, digest, inspect, require


def prepare(root, engine):
    source = root / "collection source"
    source.mkdir()
    for ext in ("bee", "go"):
        shutil.copyfile(FIXTURES / f"collections.{ext}", source / f"collections.{ext}")
    env = dict(
        os.environ,
        GOWORK="off",
        CGO_ENABLED="0",
        GOPROXY="off",
        GOTOOLCHAIN="local",
        GOFLAGS="",
        PYTHONPATH=str(ROOT),
    )
    opts = {"cwd": source, "env": env, "input": b"", "capture_output": True, "timeout": 300}
    direct = root / "direct"
    built = subprocess.run(
        ["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w", "-o", direct, "collections.go"],
        check=False,
        **opts,
    )
    require(built.returncode == 0, f"direct build failed {built.stderr[-1000:]!r}")
    commands = {"direct": [direct]}
    report = {
        "go": subprocess.check_output(["go", "version"], env=env, text=True).strip(),
        "direct": {"sha256": digest(direct), "bytes": direct.stat().st_size},
        "engine": {"sha256": digest(engine), "bytes": engine.stat().st_size},
        "bee_source": digest(source / "collections.bee"),
        "go_source": digest(source / "collections.go"),
    }
    for mode in ("native", "linked"):
        hive = root / (mode + ".hive")
        built = subprocess.run(
            [
                sys.executable,
                "-m",
                "b_lang.cli",
                "build",
                "collections.bee",
                "--edition",
                "0.39-preview",
                "--strict",
                "--target",
                "hive",
                "--go-" + mode,
                "-o",
                hive,
            ],
            check=False,
            **opts,
        )
        require(built.returncode == 0, f"{mode} build failed {built.stderr[-1000:]!r}")
        report[mode] = inspect(hive)
        commands[mode] = [engine, "run", "--expect-sha256", report[mode]["sha256"], hive]
    shutil.rmtree(source)
    return commands, report


def measure(root, commands, report):
    pin = json.loads((FIXTURES / "collections-go1.27.4-darwin-arm64.json").read_bytes())
    data = json.dumps(list(cases()), ensure_ascii=False, separators=(",", ":")).encode()
    report["inputs"] = sha256(data).hexdigest()
    require(
        report["inputs"] == pin["inputs"]
        and report["bee_source"] == pin["bee"]
        and report["go_source"] == pin["direct"],
        "workload differs from the original study",
    )
    results = {}
    report["reference"] = pin["reference"]
    samples = report["samples"] = []
    # Each possible order occurs twice per cache state. Both Hives get
    # their own private home and reuse it exactly once in the same round.
    for i, order in enumerate(list(permutations(commands)) * 2):
        homes = {name: root / f"{i}-{name}" for name in order}
        for path in homes.values():
            path.mkdir()
        for state in ("fresh", "reuse"):
            elapsed = {}
            for name in order:
                home = homes[name]
                env = {"PATH": "", "HOME": str(home), "BPACK_CACHE": str(home / "cache")}
                start = perf_counter_ns()
                run = subprocess.run(
                    commands[name], cwd=home, input=data, check=False, capture_output=True, env=env, timeout=120
                )
                elapsed[name] = (perf_counter_ns() - start) / 1e6
                require(run.returncode == 0 and not run.stderr, f"failed {name} {run.stderr[:300]!r}")
                if name not in results:
                    canon = answers(run.stdout)
                    require(
                        sha256("\n".join(canon).encode()).hexdigest() == pin["reference"],
                        f"{name} disagrees with direct Go",
                    )
                    require(
                        len(canon) == 4 and all(len(json.loads(x)) == 6475 for x in canon),
                        f"unexpected answer count for {name}",
                    )
                    results[name] = run.stdout
                require(results[name] == run.stdout, f"output changed on {name} launch {i}, {state}")
            samples.append({"iteration": i, "condition": state, "order": order, "ms": elapsed})
        for path in homes.values():
            shutil.rmtree(path)
        print(f"round {i + 1}/12 checked", flush=True)
    require(results["linked"] == results["native"], "Bee output bytes changed")
    report["output"] = {
        name: {"bytes": len(data), "sha256": sha256(data).hexdigest()} for name, data in results.items()
    }
    for state in ("fresh", "reuse"):
        rows = [s["ms"] for s in samples if s["condition"] == state]
        report[state] = {
            "median_ms": {name: median(r[name] for r in rows) for name in commands},
            "linked_before_workers": sum(r["linked"] < r["native"] for r in rows),
            "linked_before_direct": sum(r["linked"] < r["direct"] for r in rows),
        }
        print(state, report[state])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a fresh report path")
    with tempfile.TemporaryDirectory(prefix="bee-linked-") as work:
        root = Path(work).resolve()
        commands, report = prepare(root, args.engine.resolve(strict=True))
        measure(root, commands, report)
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
