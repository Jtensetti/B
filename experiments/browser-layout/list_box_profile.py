"""Lock Bee's retained-list allocation cost without changing the runtime."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import article_decode as article
from dictionaries import trial
from measure import digest
import noise


ITEMS = 4096
GO_VERSION = "go version go1.25.14 linux/amd64"
LOCKS = {
    "nested": (16385, "c2c18c73668d11f746481f16155f16ec835148e3a9a43c14049b36da438b6b76"),
    "empty": (12289, "395ff8a01032eebc168d6a4ee6988ae52e74de6170383abced02f7ec07cb26bf"),
    "flat": (8193, "cb113f74dc19a08fcacd246b84ca69e1dff17209792ea3bd8d1b34397f5eca92"),
    "nested_late_type": (
        16388, "70182546c08a0bb2d12b8506d4e37cd098f1d765c77b866c46b05df746e37e82"
    ),
    "flat_late_type": (
        8196, "f09a0c8a55a96c42746ccfcedea1985e938d66d3d05536d6a2b14136347cee72"
    ),
}


def locked_cases():
    nested = b"[" + b",".join([b"[0]"] * ITEMS) + b"]"
    empty = b"[" + b",".join([b"[]"] * ITEMS) + b"]"
    flat = b"[" + b",".join([b"0"] * ITEMS) + b"]"
    cases = {
        "nested": {"program": "nested", "data": nested,
                   "nonempty_lists": ITEMS + 1},
        "empty": {"program": "nested", "data": empty, "nonempty_lists": 1},
        "flat": {"program": "flat", "data": flat, "nonempty_lists": 1},
        "nested_late_type": {
            "program": "nested",
            "data": b"[" + b",".join([b"[0]"] * (ITEMS - 1) + [b"[true]"]) + b"]",
        },
        "flat_late_type": {
            "program": "flat",
            "data": b"[" + b",".join([b"0"] * (ITEMS - 1) + [b"true"]) + b"]",
        },
    }
    for name, case in cases.items():
        size, sha = LOCKS[name]
        if len(case["data"]) != size or digest(case["data"]) != sha:
            raise ValueError(f"locked {name} fixture changed")
    return cases


def revision(repo):
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def build_bvm(go, repo, output):
    subprocess.run(
        [go, "build", "-mod=vendor", "-trimpath", "-buildvcs=false", "-o", output, "."],
        cwd=repo / "b_lang" / "nativevm", check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def build_programs(bvm, root):
    programs = {}
    for name in ("nested", "flat"):
        source = HERE / f"list_box_{name}.bee"
        binary, bir = root / name, root / f"{name}.bir"
        subprocess.run(
            [bvm, "build", source, "--edition", "0.38", "-o", binary],
            cwd=HERE, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        subprocess.run(
            [bvm, "build", source, "--edition", "0.38", "--target", "bir", "-o", bir],
            cwd=HERE, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        programs[name] = {"binary": binary, "bir": bir,
                          "binary_sha256": digest(binary.read_bytes()),
                          "bir_sha256": digest(bir.read_bytes())}
    return programs


def observe(binary, data):
    run = subprocess.run([binary], input=data, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, timeout=30)
    return ({"code": run.returncode, "stdout": digest(run.stdout),
             "stderr": digest(run.stderr), "stdout_bytes": len(run.stdout),
             "stderr_bytes": len(run.stderr)}, run.stdout, run.stderr)


def check_behavior(programs, cases):
    valid, diagnostics = {}, {}
    for name in ("nested", "empty", "flat"):
        case = cases[name]
        expected = case["data"] + b"\n"
        rows = {}
        raw = {}
        for arm in ("baseline", "candidate"):
            observation, stdout, stderr = observe(
                programs[arm][case["program"]]["binary"], case["data"])
            rows[arm], raw[arm] = observation, (stdout, stderr)
        passed = all(row["code"] == 0 and row["stderr_bytes"] == 0
                     for row in rows.values())
        passed &= all(stdout == expected for stdout, _ in raw.values())
        passed &= raw["baseline"] == raw["candidate"]
        valid[name] = {"valid": passed, "expected_stdout": digest(expected),
                       "observations": rows}
    for name in ("nested_late_type", "flat_late_type"):
        case = cases[name]
        rows = {}
        raw = {}
        for arm in ("baseline", "candidate"):
            observation, stdout, stderr = observe(
                programs[arm][case["program"]]["binary"], case["data"])
            rows[arm], raw[arm] = observation, (stdout, stderr)
        passed = all(row["code"] != 0 and row["stdout_bytes"] == 0
                     and row["stderr_bytes"] > 0 for row in rows.values())
        passed &= rows["baseline"]["code"] == rows["candidate"]["code"]
        passed &= raw["baseline"] == raw["candidate"]
        diagnostics[name] = {"valid": passed, "observations": rows}
    return {"valid": all(row["valid"] for row in valid.values()), "cases": valid}, {
        "valid": all(row["valid"] for row in diagnostics.values()), "cases": diagnostics}


def timing_gates(blocks):
    losses = []
    for block in blocks:
        old, new = block["stats"]["baseline"], block["stats"]["candidate"]
        gates = {
            "median_ns": new["median_ns"] <= old["median_ns"],
            "p95_ns": new["p95_ns"] <= old["p95_ns"],
            "median_kib": new["median_kib"] * 100 <= old["median_kib"] * 105,
        }
        block["gates"] = gates
        losses.extend({"block": block["block"], "metric": metric,
                       "change_percent": block["ab_percent"][metric]}
                      for metric, passed in gates.items() if not passed)
    return losses


def compare_fresh(peak, programs, name, case, size, blocks):
    arms = ["baseline", "candidate", "control"]
    binaries = {
        "baseline": programs["baseline"][case["program"]]["binary"],
        "candidate": programs["candidate"][case["program"]]["binary"],
        "control": programs["candidate"][case["program"]]["binary"],
    }
    expected = digest(case["data"] + b"\n")
    samples = []
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(case["data"])
        for turn in range(size * blocks + 1):
            order = arms[turn % len(arms):] + arms[:turn % len(arms)]
            for arm in order:
                samples.append({"arm": arm, "round": turn,
                                **trial(peak, binaries[arm], src, dst)})
    summaries = noise.summarize(samples, arms, size, blocks)
    losses = timing_gates(summaries)
    valid = all(row["valid"] and row["output"] == expected for row in samples)
    return {"name": name, "input": digest(case["data"]), "valid": valid,
            "performance_passed": not losses, "losses": losses,
            "blocks": summaries, "samples": samples}


def allocation_gates(baseline, candidate):
    losses = []
    for metric in ("bytes_per_op", "allocations_per_op"):
        for statistic in ("median", "p95"):
            old = baseline["stats"][metric][statistic]
            new = candidate["stats"][metric][statistic]
            if new > old:
                losses.append({"metric": metric, "statistic": statistic,
                               "baseline": old, "candidate": new,
                               "change_percent": noise.change(new, old)})
    return losses


def measure_allocations(go, repos, programs, cases, root, samples, iterations):
    results = {}
    for name in ("nested", "empty", "flat"):
        case = cases[name]
        input_path = root / f"{name}.json"
        input_path.write_bytes(case["data"])
        arms = {}
        for arm in ("baseline", "candidate"):
            arms[arm] = article.allocation_measure(
                go, repos[arm] / "b_lang" / "nativevm",
                programs[arm][case["program"]]["bir"], input_path,
                samples, iterations)
        losses = allocation_gates(arms["baseline"], arms["candidate"])
        results[name] = {"valid": all(row["valid"] for row in arms.values()),
                         "performance_passed": not losses, "losses": losses,
                         "arms": arms}
    return results


def parse_list_box_profile(log):
    total = article.PROFILE_TOTAL.search(log)
    if not total:
        raise ValueError("allocation profile did not report a total")
    lines = [(0 if flat == "." else int(flat),
              0 if cumulative == "." else int(cumulative), source)
             for flat, cumulative, source in article.PROFILE_LINE.findall(log)]

    def sum_column(fragment, column):
        return sum(row[column] for row in lines if fragment in row[2])

    schema = sum_column("plan := m.documentPlan(", 1)
    read = sum_column("v, ok := p.read(plan)", 1)
    if not schema or not read:
        raise ValueError("profile is missing the typed document root")
    boxes = sum_column("return items, true", 0)
    decoder = schema + read
    if boxes > decoder:
        raise ValueError("list boxes exceed decoder allocations")
    return {"total_objects": int(total.group(1)), "decoder_objects": decoder,
            "schema_objects": schema, "return_box_objects": boxes}


def profile_allocations(go, nativevm, bir, input_path, root, label, iterations):
    profile = root / f"{label}.pprof"
    binary = root / f"{label}.test"
    env = dict(os.environ, BEE_BENCH_COMB=str(bir), BEE_BENCH_INPUT=str(input_path),
               CGO_ENABLED="0", GOFLAGS="", GOWORK="off", GOENV="off",
               GOTOOLCHAIN="local", GOPROXY="off")
    command = [str(go), "test", "-mod=vendor", "-run", "^$", "-bench",
               "^BenchmarkRuntimeProgram$", f"-benchtime={iterations}x", "-count=1",
               "-benchmem", f"-memprofile={profile}", "-memprofilerate=1", "-o", str(binary)]
    run = subprocess.run(command, cwd=nativevm, env=env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    if run.returncode != 0:
        raise RuntimeError(run.stderr or run.stdout)
    benchmarks = article.parse_benchmarks(run.stdout)
    if len(benchmarks) != 1:
        raise ValueError("profile benchmark did not report one sample")
    listed = subprocess.run(
        [str(go), "tool", "pprof", "-alloc_objects", "-list",
         "b-lang/bvm.*(documentCursor.*read|scanTypedJSONDocument)$", str(profile)],
        cwd=nativevm, env=env, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60)
    if listed.returncode != 0:
        raise RuntimeError(listed.stderr or listed.stdout)
    parsed = parse_list_box_profile(listed.stdout)
    # Go 1.25 uses the 1x run as calibration unless it is also the requested run.
    operations = iterations + (1 if iterations > 1 else 0)
    return {"valid": True, "benchmark": benchmarks[0], "profile_operations": operations,
            "return_boxes_per_op": parsed["return_box_objects"] / operations,
            "profile_sha256": digest(profile.read_bytes()),
            "listing_sha256": digest(listed.stdout.encode()), **parsed}


def box_gate(name, baseline, candidate):
    limit = baseline / 2 if name == "nested" else baseline
    passed = candidate <= limit
    return {"passed": passed, "limit": limit,
            "change_percent": noise.change(candidate, baseline)}


def measure_profiles(go, repos, programs, cases, root, iterations):
    results = {}
    for name in ("nested", "empty"):
        case = cases[name]
        input_path = root / f"profile-{name}.json"
        input_path.write_bytes(case["data"])
        arms = {}
        for arm in ("baseline", "candidate"):
            arms[arm] = profile_allocations(
                go, repos[arm] / "b_lang" / "nativevm",
                programs[arm][case["program"]]["bir"], input_path, root,
                f"{arm}-{name}", iterations)
        expected = case["nonempty_lists"]
        baseline_locked = arms["baseline"]["return_boxes_per_op"] == expected
        gate = box_gate(name, arms["baseline"]["return_boxes_per_op"],
                        arms["candidate"]["return_boxes_per_op"])
        results[name] = {"valid": baseline_locked and all(row["valid"] for row in arms.values()),
                         "expected_baseline_boxes_per_op": expected,
                         "box_gate": gate,
                         "performance_passed": gate["passed"],
                         "losses": [] if gate["passed"] else [{
                             "metric": "return_boxes_per_op",
                             "baseline": arms["baseline"]["return_boxes_per_op"],
                             "candidate": arms["candidate"]["return_boxes_per_op"],
                             "required_max": gate["limit"],
                             "change_percent": gate["change_percent"],
                         }], "arms": arms}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline_repo", type=Path)
    parser.add_argument("candidate_repo", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--go", type=Path, default=Path("go"))
    parser.add_argument("--blocks", type=int, default=3)
    parser.add_argument("--size", type=int, default=21)
    parser.add_argument("--allocation-samples", type=int, default=7)
    parser.add_argument("--allocation-iterations", type=int, default=21)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("the list-box protocol uses the Linux peak-RSS wrapper")
    if (args.blocks < 1 or args.size < 2 or args.allocation_samples < 2
            or args.allocation_iterations < 1):
        parser.error("sample counts must retain a warm control and measurable tail")
    repos = {"baseline": args.baseline_repo.resolve(),
             "candidate": args.candidate_repo.resolve()}
    if any(not (repo / "b_lang" / "nativevm").is_dir() for repo in repos.values()):
        parser.error("both repositories must contain b_lang/nativevm")
    go_version = subprocess.check_output([args.go, "version"], text=True).strip()
    if go_version != GO_VERSION:
        parser.error(f"the locked protocol requires {GO_VERSION}")
    os.environ.update(LC_ALL="C", CGO_ENABLED="0", GOFLAGS="", GOWORK="off",
                      GOENV="off", GOTOOLCHAIN="local", GOPROXY="off")
    for key in ("GOGC", "GOMEMLIMIT", "GOMAXPROCS", "GODEBUG", "GOEXPERIMENT", "GOARM64"):
        os.environ.pop(key, None)
    cases = locked_cases()
    report = {
        "protocol": "bee-list-box-1", "go": go_version,
        "blocks": args.blocks, "size": args.size,
        "allocation_samples": args.allocation_samples,
        "allocation_iterations": args.allocation_iterations,
        "revisions": {arm: revision(repo) for arm, repo in repos.items()},
        "inputs": {name: {"sha256": digest(case["data"]), "bytes": len(case["data"]),
                          "program": case["program"],
                          **({"nonempty_lists": case["nonempty_lists"]}
                             if "nonempty_lists" in case else {})}
                   for name, case in cases.items()},
        "sources": {name: digest((HERE / name).read_bytes()) for name in (
            "list_box_profile.py", "list_box_nested.bee", "list_box_flat.bee",
            "article_decode.py", "noise.py", "dictionaries.py", "measure.py", "peak.c")},
    }
    with args.output.open("x") as output, tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        try:
            peak = root / "peak"
            subprocess.run(["cc", HERE / "peak.c", "-o", peak], check=True)
            programs = {}
            for arm, repo in repos.items():
                arm_root = root / arm
                arm_root.mkdir()
                bvm = arm_root / "bvm"
                build_bvm(args.go, repo, bvm)
                programs[arm] = build_programs(bvm, arm_root)
            report["programs"] = {
                arm: {name: {key: value for key, value in built.items()
                             if key.endswith("sha256")}
                      for name, built in arm_programs.items()}
                for arm, arm_programs in programs.items()}
            report["correctness"], report["diagnostics"] = check_behavior(programs, cases)
            report["fresh_process"] = {
                name: compare_fresh(peak, programs, name, cases[name], args.size, args.blocks)
                for name in ("nested", "empty", "flat")}
            report["allocations"] = measure_allocations(
                args.go, repos, programs, cases, root,
                args.allocation_samples, args.allocation_iterations)
            report["allocation_profiles"] = measure_profiles(
                args.go, repos, programs, cases, root, args.allocation_iterations)
            validity = [report["correctness"]["valid"], report["diagnostics"]["valid"]]
            validity.extend(case["valid"] for case in report["fresh_process"].values())
            validity.extend(case["valid"] for case in report["allocations"].values())
            performance = [case["performance_passed"]
                           for case in report["fresh_process"].values()]
            performance.extend(case["performance_passed"]
                               for case in report["allocations"].values())
            validity.extend(case["valid"] for case in report["allocation_profiles"].values())
            performance.extend(case["performance_passed"]
                               for case in report["allocation_profiles"].values())
            report["valid"] = all(validity)
            report["qualified"] = report["valid"] and all(performance)
        finally:
            json.dump(report, output, indent=2)
            output.write("\n")
    concise = {"valid": report["valid"], "qualified": report["qualified"],
               "correctness": report["correctness"]["valid"],
               "diagnostics": report["diagnostics"]["valid"],
               "timing_losses": {name: case["losses"]
                                  for name, case in report["fresh_process"].items()},
               "allocation_losses": {name: case["losses"]
                                      for name, case in report["allocations"].items()},
               "profiles": {name: {
            "valid": case["valid"], "losses": case["losses"],
            "boxes_per_op": {arm: row["return_boxes_per_op"]
                             for arm, row in case["arms"].items()}}
            for name, case in report["allocation_profiles"].items()}}
    print(json.dumps(concise, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
