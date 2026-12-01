"""Register, measure without labels, then score independently supplied library upgrades."""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TIMEOUT = 180
METHOD = {"E_TYPE": "static", "E_ARITY": "static", "E_FOREIGN": "static",
          "E_API_SIGNATURE": "static", "E_API_BEHAVIOR": "isolated",
          "E_API_OBSERVATION": "isolated"}
HEX = re.compile(r"[a-f0-9]{64}")
CASE_ID = re.compile(r"[A-Za-z0-9_-]+")
PROVIDER_EXT = {".py", ".pyi", ".go", ".rs", ".cs", ".js", ".cjs", ".mjs", ".ts"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    return digest(path.read_bytes())


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def read(path):
    return json.loads(path.read_bytes())


def method_hash():
    return digest(canonical([file_hash(HERE / n) for n in ("PROTOCOL.md", "evaluate.py")]))


def write_once(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")
    print(f"{file_hash(path)}  {path}", flush=True)


def inventory(root):
    require(root.is_dir() and not root.is_symlink(), "Invalid corpus root")
    records = {}
    for case in sorted(root.iterdir()):
        require(case.is_dir() and not case.is_symlink() and CASE_ID.fullmatch(case.name), f"Invalid case: {case}")
        base, cand = case / "baseline", case / "candidate"
        require({p.name for p in case.iterdir()} == {"baseline", "candidate", "inputs.json"}
                and (base / "main.bee").is_file() and cand.is_dir(), f"Incomplete case {case.name}")
        files = []
        replacements = []
        for f in sorted(case.rglob("*")):
            require(not f.is_symlink(), f"Symlink in {case.name}")
            if f.is_dir():
                continue
            require(f.is_file() and "__pycache__" not in f.parts and
                    f.suffix not in {".pyc", ".pyo"} and not f.name.endswith(".api-lock.json"),
                    f"Unexpected generated input: {f}")
            rel = f.relative_to(case)
            if rel.parts[0] == "candidate":
                dest = base / f.relative_to(cand)
                require(f.suffix in PROVIDER_EXT and dest.is_file(), f"Invalid replacement: {rel}")
                replacements.append(rel)
            files.append([rel.as_posix(), file_hash(f)])
        require(replacements and isinstance(read(case / "inputs.json"), dict), f"No replacement or inputs: {case.name}")
        records[case.name] = digest(canonical(files))
    require(records, "Empty corpus")
    return records


def register(args):
    require(HEX.fullmatch(args.oracle_sha256) and re.fullmatch(r"[a-f0-9]{40}", args.engine_revision),
            "Use full lowercase SHA-256 for oracle and Git SHA-1 for engine")
    require(args.plan.is_file() and args.plan.stat().st_size > 0, "A written sampling plan is required")
    write_once(args.out, {"schema": "b-blind-registration-v1", "cohort": args.cohort,
                          "engine": args.engine_revision, "method_sha256": method_hash(),
                          "plan_sha256": file_hash(args.plan), "oracle_sha256": args.oracle_sha256,
                          "cases": inventory(args.corpus)})


def registration(path):
    reg = read(path)
    require(reg["schema"] == "b-blind-registration-v1" and reg["method_sha256"] == method_hash(),
            "Use the registered protocol and evaluator revision")
    return reg


def invoke(project, engine, *command):
    env = {**os.environ, "PYTHONPATH": str(engine), "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1", "B_PROGRAM_DIR": str(project)}
    try:
        proc = subprocess.run([sys.executable, "-P", "-m", "b_lang.cli", *command],
                              cwd=project, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"rc": None, "stderr": type(exc).__name__}
    return {"rc": proc.returncode, "stderr": proc.stderr.decode("utf8", errors="replace"),
            "stdout": proc.stdout.decode("utf8", errors="replace")}


def measure_case(case, engine):
    with tempfile.TemporaryDirectory(prefix="b-blind-") as tmp:
        project = Path(tmp) / "project"
        shutil.copytree(case / "baseline", project)
        calibration = invoke(project, engine, "qualify", "main.bee", "--cases", str(case / "inputs.json"))
        row = {"calibration": calibration}
        if calibration["rc"] != 0:
            return row
        lock = project / "main.bee.api-lock.json"
        row["lock_sha256"] = file_hash(lock)
        row["baseline"] = invoke(project, engine, "check", "main.bee", "--strict")
        if row["baseline"]["rc"] != 0:
            return row
        # A fresh baseline copy discards import/build caches from calibration.
        clean = Path(tmp) / "candidate-project"
        shutil.copytree(case / "baseline", clean)
        shutil.copyfile(lock, clean / lock.name)
        shutil.copytree(case / "candidate", clean, dirs_exist_ok=True)
        row["candidate"] = invoke(clean, engine, "check", "main.bee", "--strict")
        return row


def measure(args):
    reg = registration(args.registration)
    require(inventory(args.corpus) == reg["cases"], "Corpus changed after registration")
    engine = args.engine_root.resolve()
    def git(*args):
        return subprocess.check_output(["git", "-C", str(engine), *args], text=True).strip()
    require(git("rev-parse", "HEAD") == reg["engine"], "Incorrect B engine revision")
    require(not git("status", "--porcelain", "--untracked-files=all", "--", "b_lang", "b_examples",
                    "dotnet", "go", "rust"), "Use a clean checkout for B's implementation")
    corpus = args.corpus.resolve()
    rows = {cid: measure_case(corpus / cid, engine) for cid in reg["cases"]}
    # Detect accidental edits during the run, including input files modified by a provider.
    require(inventory(corpus) == reg["cases"], "Corpus changed during measurement")
    write_once(args.out, {"schema": "b-blind-observations-v1", "registration_sha256": file_hash(args.registration),
                          "environment": {"python": sys.version, "platform": platform.platform()},
                          "cases": rows})


def attribute(stderr, expected):
    for line in stderr.splitlines():
        # Compiler diagnostics come from stderr. No credit for incidental stdout, a traceback,
        # two unrelated lines, or a call name that is only a prefix of the expected symbol.
        diag = re.fullmatch(r"B check: (E_\w+): (.+)", line)
        if not diag:
            continue
        code, message = diag.groups()
        for item in expected:
            if code != item["code"]:
                continue
            symbol, detail = item["symbol"], item.get("detail", "")
            if not re.search(r"(?<![\w.:/])" + re.escape(symbol) + r"(?![\w./])", message):
                continue
            if code.startswith("E_API_") and not message.startswith((symbol + ":", symbol + " on ")):
                continue
            if detail and detail not in message:
                continue
            if code == "E_API_OBSERVATION" and not message.endswith(": " + detail):
                continue
            return METHOD[code]
    return None


def bound(k, n):
    """One-sided exact 95% binomial lower limit via P_p(X >= k) = 0.05."""
    if k == 0:
        return 0.0
    if k == n:
        return 0.05 ** (1 / n)
    coeff = [math.lgamma(n + 1) - math.lgamma(j + 1) - math.lgamma(n - j + 1)
             for j in range(k, n + 1)]
    lo, hi = 0.0, 1.0
    for _ in range(55):
        p = (lo + hi) / 2
        tail = math.fsum(math.exp(c + j * math.log(p) + (n-j) * math.log1p(-p))
                         for j, c in enumerate(coeff, k))
        if tail < 0.05:
            lo = p
        else:
            hi = p
    return lo


def score(args):
    reg = registration(args.registration)
    require(file_hash(args.oracle) == reg["oracle_sha256"], "Oracle hash differs from registration")
    require(file_hash(args.observations) == args.observations_sha256, "Recorded observations hash differs")
    obs = read(args.observations)
    require(obs["schema"] == "b-blind-observations-v1" and
            obs["registration_sha256"] == file_hash(args.registration), "Observations registration mismatch")
    labels = read(args.oracle)["cases"]
    ids = {x["id"] for x in labels}
    require(len(labels) == len(ids) and ids == reg["cases"].keys() == obs["cases"].keys(), "Oracle/observations coverage mismatch")
    details = {}
    groups = []
    summary = Counter()
    for label in labels:
        cid, kind = label["id"], label["kind"]
        require(kind in {"fault", "control"} and label["group"].strip() and label["family"].strip(), "Invalid oracle label")
        if kind == "fault":
            groups.append(label["group"])
            require(label["diagnostics"], f"Missing diagnostics for {cid}")
            for d in label["diagnostics"]:
                require(d["code"] in METHOD and d["symbol"].strip() and
                        (d["code"] not in {"E_FOREIGN","E_API_OBSERVATION"} or d.get("detail","").strip()),
                        f"Invalid attribution rule in {cid}")
        entry = obs["cases"][cid]
        run = entry.get("candidate", {})
        if entry["calibration"]["rc"] != 0 or entry.get("baseline", {}).get("rc") != 0 or run.get("rc") is None:
            outcome = "unresolved"
        elif run["rc"] == 0:
            outcome = "accepted" if kind == "control" else "missed"
        elif kind == "control":
            outcome = "rejected"
        else:
            outcome = (attribute(run["stderr"], label["diagnostics"]) if run["rc"] == 1 else None) or "unattributed"
        details[cid] = {"kind": kind, "family": label["family"], "group": label["group"], "outcome": outcome}
        summary[(kind, outcome)] += 1
    n = len(groups)
    controls = len(labels)-n
    require(n and controls, "A study requires both faulty and correct upgrades")
    hits = summary["fault", "static"] + summary["fault", "isolated"]
    accepted = summary["control", "accepted"]
    infer = reg["cohort"] == "confirmatory" and len(set(groups)) == n
    lower = bound(hits, n) if infer else None
    write_once(args.out, {"registration_sha256": file_hash(args.registration), "observations_sha256": args.observations_sha256,
                          "cohort": reg["cohort"], "faults": n, "distinct_fault_groups": len(set(groups)),
                          "detected": hits, "controls": controls, "controls_accepted": accepted,
                          "observed_sensitivity": hits/n, "conditional_lower_95": lower,
                          "meets_numeric_gate": infer and n >= 300 and controls >= 300 and accepted == controls and lower >= .99,
                          "counts": {kind: {k: v for (t,k), v in sorted(summary.items()) if t==kind}
                                     for kind in ("fault","control")}, "cases": details})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    enroll = sub.add_parser("register")
    enroll.add_argument("corpus", type=Path)
    enroll.add_argument("--cohort", choices=("pilot", "confirmatory"), required=True)
    enroll.add_argument("--plan", type=Path, required=True)
    enroll.add_argument("--oracle-sha256", required=True)
    enroll.add_argument("--engine-revision", required=True)
    collect = sub.add_parser("measure")
    collect.add_argument("registration", type=Path)
    collect.add_argument("corpus", type=Path)
    collect.add_argument("--engine-root", type=Path, default=REPO)
    analyze = sub.add_parser("score")
    analyze.add_argument("registration", type=Path)
    analyze.add_argument("observations", type=Path)
    analyze.add_argument("oracle", type=Path)
    analyze.add_argument("--observations-sha256", required=True)
    for cmd in (enroll,collect,analyze):
        cmd.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "Use a new output file; previous runs are immutable")
    {"register": register, "measure": measure, "score": score}[args.action](args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as err:
        sys.exit(f"Evaluation failed: {err}")
