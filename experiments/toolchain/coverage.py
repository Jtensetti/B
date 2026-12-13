"""Measure build coverage over pinned Git sources. Never run the resulting applications."""
import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import time


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PLAN = HERE / "corpus.json"
PLAN_SHA256 = "b5f24b7297d15d3e97485df76f07146c7e4fb8502f22484f06cc6d61c03d5e89"
NORMAL = {"accepted", "rejected"}
RESULTS = ("byte_match", "mismatch", "reference_only", "candidate_only", "both_rejected", "error")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def extract(repo, source, root):
    """Check completeness separately from archive contents. Ignore mutable checkouts."""
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, "-c", "core.autocrlf=false", *args])

    commit = source["commit"]
    tree = git("rev-parse", commit + "^{tree}").decode().strip()
    if tree != source["tree"]:
        raise ValueError(f"unexpected tree for {commit}")
    tracked = git("ls-tree", "-r", "--name-only", "-z", commit).decode().split("\0")
    selected = {name for name in tracked if name.endswith(".bee") or Path(name).name == "b.toml"}
    if selected != set(source["files"]):
        raise ValueError(f"incomplete inventory for {commit}")
    archive = git("archive", "--format=tar", commit)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for name, expected in source["files"].items():
            member = tar.getmember(name)
            if not member.isfile() or Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError(f"unexpected source member {name}")
            raw = tar.extractfile(member).read()
            if digest(raw) != expected:
                raise ValueError(f"pinned bytes changed for {name}")
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(raw)


def compile_one(engine, name, mode, root, plan, checker, hive=None):
    """Separate language rejections from process, protocol and Comb failures."""
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        product = Path(temp) / "output.comb"
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        env.update(PATH="", NO_EMOJI="1", HOME=temp, USERPROFILE=temp, TMPDIR=temp,
                   TEMP=temp, TMP=temp, BPACK_CACHE=str(Path(temp) / "cache"))

        def call(*args, stdin=b""):
            return subprocess.run(args, cwd=root, env=env, input=stdin, capture_output=True,
                                  timeout=plan["timeout_seconds"])

        def detail(raw):
            text = raw.decode("utf8", "replace").strip()
            for local in (temp, str(root), str(engine), str(hive) if hive else ""):
                if local:
                    text = text.replace(local, "<local>")
            return text[:200]

        phase = "compile"
        try:
            if mode == "hive":
                proc = call(engine, "run", hive, stdin=(root / name).read_bytes())
            else:
                extra = ["--frontend", "bee"] if mode == "bee" else []
                proc = call(engine, "build", name, "--edition", plan["edition"],
                            "--target", plan["target"], "-o", product, *extra)
            if proc.returncode:
                error = detail(proc.stderr)
                match = re.match(r"^(E_[A-Z0-9_]+):", error)
                if (mode != "hive" and proc.returncode == 1 and match and
                        match[1] not in {"E_IO", "E_BIR", "E_USAGE", "E_INTERNAL"} and
                        not product.exists() and not proc.stdout):
                    return {"status": "rejected", "reason": match[1], "detail": error}, None
                status = "crash" if (proc.returncode < 0 or proc.returncode >= 128 or
                                     "panic:" in error or "runtime error:" in error) else "process_failure"
                return {"status": status, "exit": proc.returncode, "reason": error}, None
            if proc.stderr or (mode != "hive" and (proc.stdout or not product.is_file())):
                return {"status": "protocol_failure", "reason": detail(proc.stderr) or "bad output"}, None
            raw = proc.stdout if mode == "hive" else product.read_bytes()
            doc = json.loads(raw)
            if not isinstance(doc, dict):
                return {"status": "protocol_failure", "reason": "expected an object"}, None
            if mode == "hive" and "error" in doc:
                code, line = doc["error"], doc.get("line")
                if (isinstance(code, str) and re.fullmatch("E_[A-Z0-9_]+", code) and
                        type(line) is int and line > 0 and not {"schema", "statements"} & doc.keys()):
                    return {"status": "rejected", "reason": code, "line": line}, None
                return {"status": "protocol_failure", "reason": "invalid diagnostic"}, None
            identity = {"sha256": digest(raw), "bytes": len(raw)}
            if (doc.get("schema") != "bir" or doc.get("language_edition") != plan["edition"]
                    or "error" in doc):
                return dict(identity, status="invalid_comb", reason="wrong schema or edition"), None
            phase = "validation"
            if mode == "hive":
                product.write_bytes(raw)
            validated = call(checker, "check", product)
            if validated.returncode or validated.stderr or validated.stdout:
                return dict(identity, status="invalid_comb", exit=validated.returncode,
                            reason=detail(validated.stderr) or "wire validation failed"), None
            return dict(identity, status="accepted"), raw
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "reason": phase + " timeout"}, None
        except (ValueError, RecursionError) as exc:
            return {"status": "protocol_failure", "reason": str(exc)[:160]}, None
        except OSError as exc:
            return {"status": "io_failure", "reason": type(exc).__name__}, None


def compare(name, root, plan, engine, candidate, hive):
    ref, expected = compile_one(engine, name, "reference", root, plan, engine)
    test, observed = compile_one(candidate, name, "hive" if hive else "bee", root, plan, engine, hive)
    item = dict(path=name, reference=ref, candidate=test)
    if ref["status"] not in NORMAL or test["status"] not in NORMAL:
        result = "error"
    elif expected is None and observed is None:
        result = "both_rejected"
    elif expected is None:
        result = "candidate_only"
    elif observed is None:
        result = "reference_only"
    elif expected == observed:
        result = "byte_match"
    else:
        result = "mismatch"
        item["first_different_byte"] = next((i for i, (a, b) in enumerate(zip(expected, observed))
                                             if a != b), min(len(expected), len(observed)))
    item["result"] = result
    return item


def summarize(rows):
    counts = Counter(r["result"] for r in rows)
    return dict(paths=len(rows), results={k: counts[k] for k in RESULTS},
                statuses={side: dict(Counter(r[side]["status"] for r in rows))
                          for side in ("reference", "candidate")},
                rejections={side: dict(Counter(r[side]["reason"] for r in rows
                                           if r[side]["status"] == "rejected"))
                            for side in ("reference", "candidate")})


def live_inventory(plan):
    """Measure committed sources outside the old study without changing its inputs."""
    def git(*args):
        return subprocess.check_output(["git", "-C", REPO, "-c", "core.autocrlf=false", *args])

    commit = git("rev-parse", "HEAD").decode().strip()
    tree = git("rev-parse", commit + "^{tree}").decode().strip()
    files = {}
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", commit))) as tar:
        for member in tar:
            if member.name.endswith(".bee") or Path(member.name).name == "b.toml":
                if not member.isfile():
                    raise ValueError(f"non-regular input {member.name}")
                files[member.name] = digest(tar.extractfile(member).read())
    source = dict(repository=plan["sources"][0]["repository"], commit=commit, tree=tree, files=files)
    return {**plan, "sources": [source]}


def measure(args):
    raw = PLAN.read_bytes().replace(b"\r\n", b"\n")
    if digest(raw) != PLAN_SHA256:
        raise ValueError("the frozen corpus changed")
    plan = json.loads(raw)
    if args.current:
        plan = live_inventory(plan)
        raw = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    engine = args.engine.resolve(strict=True)
    candidate = args.bee_engine.resolve(strict=True) if args.bee_engine else engine
    hive = args.compiler.resolve(strict=True) if args.compiler else None
    report = dict(corpus_sha256=PLAN_SHA256, edition=plan["edition"], target=plan["target"],
                  timeout_seconds=plan["timeout_seconds"], reference_sha256=digest(engine.read_bytes()),
                  candidate_sha256=digest(candidate.read_bytes()), mode="hive" if hive else "bee",
                  compiler_sha256=digest(hive.read_bytes()) if hive else None,
                  scope="current Bee HEAD" if args.current else "Bee only" if args.bee_only else "full", sources=[])
    with tempfile.TemporaryDirectory() as work:
        if any((p / "b.toml").exists() for p in Path(work).parents):
            raise ValueError("choose a temporary directory outside a Bee project")
        roots = [REPO] if args.bee_only or args.current else [REPO, args.queens]
        for i, repo in enumerate(roots):
            extract(repo, plan["sources"][i], Path(work) / str(i))
        for i in range(len(roots)):
            source = plan["sources"][i]
            rows = [compare(name, Path(work) / str(i), plan, engine, candidate, hive)
                    for name in source["files"] if name.endswith(".bee")]
            report["sources"].append(dict(repository=source["repository"], commit=source["commit"],
                                          summary=summarize(rows), rows=rows))
    report["summary"] = summarize([row for source in report["sources"] for row in source["rows"]])
    return report


def outcomes(report):
    """Keep both results for every path. A rejection can never equal a Comb digest."""
    def outcome(side):
        if side["status"] == "accepted":
            return side["sha256"]
        if side["status"] == "rejected":
            return side["reason"]
        return "!" + side["status"]

    pairs = {}
    for source in report["sources"]:
        for row in source["rows"]:
            key = source["repository"] + "/" + row["path"]
            if key in pairs:
                raise ValueError("duplicate paths in report")
            pairs[key] = [outcome(row["reference"]), outcome(row["candidate"])]
    return pairs


def compact(report):
    return {**{k: v for k, v in report.items() if k not in ("sources", "comparison")},
            "outcomes": outcomes(report)}


def unique_keys(items):
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("duplicate baseline key")
    return data


def compare_baseline(report, path):
    raw = path.read_bytes()
    old = json.loads(raw, object_pairs_hook=unique_keys)
    if any(old[key] != report[key] for key in ("corpus_sha256", "scope", "edition", "target",
                                               "timeout_seconds")):
        raise ValueError("the baseline must cover the same corpus, timeout and target")

    before = old["outcomes"] if "outcomes" in old else outcomes(old)
    after = outcomes(report)
    if before.keys() != after.keys():
        raise ValueError("the baseline contains different paths")
    drift, regressions, gains, divergences = [], [], [], []
    for name, pair in after.items():
        prior = before[name]
        if (not isinstance(prior, list) or len(prior) != 2 or
                not all(re.fullmatch(r"[a-f0-9]{64}|E_[A-Z0-9_]+", v) for v in prior)):
            raise ValueError(f"unusable baseline outcome for {name}")
        if pair[0] != prior[0]:
            drift.append(name)
        elif prior[0] == prior[1] and not prior[0].startswith("E_") and pair[0] != pair[1]:
            regressions.append(name)
        elif prior[0] != prior[1] and pair[0] == pair[1] and not pair[0].startswith("E_"):
            gains.append(name)
        if pair != prior and pair[0] != pair[1] and re.fullmatch(r"[a-f0-9]{64}", pair[1]):
            divergences.append(name)
    return dict(baseline_sha256=digest(raw), reference_changes=drift, lost_matches=regressions,
                new_matches=gains, new_divergences=divergences)


def write_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(data, out, indent=2)
        out.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True, help="production reference bvm")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--compiler", type=Path, help="self-hosted stdin compiler Hive")
    choice.add_argument("--bee-engine", type=Path, help="driver with --frontend bee")
    corpus = parser.add_mutually_exclusive_group()
    corpus.add_argument("--queens", type=Path, default=REPO.parent / "queens-hive")
    corpus.add_argument("--bee-only", action="store_true", help="explicit partial run for Bee CI")
    corpus.add_argument("--current", action="store_true", help="separate inventory of all Bee sources at HEAD")
    parser.add_argument("--out", type=Path, required=True, help="new report file")
    parser.add_argument("--against", type=Path, help="gate regressions against a full or compact report")
    parser.add_argument("--baseline-out", type=Path, help="also save a compact baseline on success")
    parser.add_argument("--require-parity", action="store_true", help="fail on any build coverage gap")
    args = parser.parse_args()
    if (args.out.exists() or (args.baseline_out and (args.baseline_out.exists() or
            args.baseline_out.resolve() == args.out.resolve()))):
        parser.error("output paths must be new and distinct")
    start = time.monotonic()
    report = measure(args)
    if args.against:
        delta = report["comparison"] = compare_baseline(report, args.against)
        print(json.dumps({key: len(value) for key, value in delta.items() if isinstance(value, list)}))
    write_json(args.out, report)
    print(json.dumps(report["summary"], sort_keys=True))
    print(f"{report['scope']} in {time.monotonic() - start:.2f} s")
    results = report["summary"]["results"]
    if results["error"]:
        return 1
    if args.against and (delta["lost_matches"] or delta["reference_changes"] or delta["new_divergences"]):
        return 2
    if args.require_parity and (results["reference_only"] or results["candidate_only"] or results["mismatch"]):
        return 3
    if args.baseline_out:
        write_json(args.baseline_out, compact(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
