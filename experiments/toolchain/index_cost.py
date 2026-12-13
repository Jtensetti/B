"""Measure exact wire sizes for the BIR index and reversible compact view."""
import argparse
import json
from pathlib import Path
import runpy
from statistics import median
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
COVERAGE = runpy.run_path(str(HERE / "coverage.py"))
VERIFY = runpy.run_path(str(REPO / "bootstrap/bir/verify.py"))
IMPACT = runpy.run_path(str(REPO / "bootstrap/bir/verify-impact.py"))
digest = COVERAGE["digest"]
TOOLS = ("index", "compact", "expand", "impact")
LIVE = ("bootstrap/compiler.bee", *(f"bootstrap/bir/{t}.bee" for t in TOOLS),
        "bootstrap/hive-policy/compiler.bee", "design/pollen/compiler.bee")
VIEWS = ("source", "comb", "index", "compact")
COMPARISONS = (("compact", "index"), ("compact", "source"), ("index", "source"),
               ("compact", "comb"), ("index", "comb"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def decode(raw):
    return json.loads(raw, object_pairs_hook=COVERAGE["unique_keys"])


def canonical(value):
    # Keep integer, float and boolean values distinct. Object order is immaterial here.
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def inventory():
    raw = (HERE / "corpus.json").read_bytes().replace(b"\r\n", b"\n")
    require(digest(raw) == COVERAGE["PLAN_SHA256"], "unexpected corpus")
    plan = decode(raw)
    checkpoint = (HERE / "checkpoint.json").read_bytes()
    baseline = decode(checkpoint)
    require(baseline["scope"] == "full" and baseline["corpus_sha256"] == digest(raw)
            and baseline["edition"] == plan["edition"] == "0.39-preview"
            and baseline["target"] == "comb", "wrong checkpoint")
    pairs = baseline["outcomes"]
    keys = {s["repository"] + "/" + p for s in plan["sources"] for p in s["files"] if p.endswith(".bee")}
    require(keys == set(pairs) and len(keys) == 432, "incomplete checkpoint")
    accepted = {}
    for path, (reference, candidate) in pairs.items():
        if reference.startswith("E_"):
            require(candidate.startswith("E_"), f"unexpected candidate-only build: {path}")
        else:
            require(reference == candidate, f"unmatched Comb: {path}")
            accepted[path] = reference
    require(len(accepted) == 103, "unexpected accepted population")
    return plan, accepted, digest(checkpoint)


def size(raw, tokenizer):
    result = {"bytes": len(raw), "sha256": digest(raw)}
    if tokenizer is not None:
        result["tokens"] = len(tokenizer.encode_ordinary(raw.decode("utf-8")))
    return result


def summarize(rows, tokens):
    complete = [r for r in rows if "error" not in r]
    result = dict(paths=len(rows), measured=len(complete), failed=len(rows) - len(complete))
    changes = [r["queries"] for r in complete]
    result["impact"] = dict(questions=sum(q["count"] for q in changes),
                            statements=sum(q["statements"] for q in changes),
                            affected=sum(q["affected"] for q in changes),
                            whole_file=sum(q["whole_file"] for q in changes),
                            no_queries=sum(q["count"] == 0 for q in changes))
    for unit in (("bytes", "tokens") if tokens else ("bytes",)):
        totals = {view: sum(r[view][unit] for r in complete) for view in VIEWS}
        comparisons = {}
        for new, old in COMPARISONS:
            savings = [r[old][unit] - r[new][unit] for r in complete]
            comparisons[f"{new}_vs_{old}"] = dict(saved=sum(savings),
                wins=sum(v > 0 for v in savings), ties=savings.count(0), losses=sum(v < 0 for v in savings))
        result[unit] = dict(totals=totals, comparisons=comparisons)
        result["impact"][unit] = {view: sum(q[unit][view] for q in changes)
                                  for view in ("pointers", "bodies", "whole_comb", "bodies_larger_or_equal")}
    return result


def measure(bee, queens, tokens):
    tokenizer = spec = None
    if tokens:
        import tiktoken
        from importlib.metadata import version
        tokenizer = tiktoken.get_encoding("o200k_base")
        spec = dict(package="tiktoken", version=version("tiktoken"), encoding=tokenizer.name, method="encode_ordinary")

    plan, accepted, checkpoint = inventory()
    bee_hash = digest(bee.read_bytes())
    live_hashes = {p: digest((REPO / p).read_bytes()) for p in LIVE}
    report = dict(corpus_sha256=COVERAGE["PLAN_SHA256"], checkpoint_sha256=checkpoint,
                  bee_sha256=bee_hash, edition=plan["edition"], tokenizer=spec,
                  frozen_population=dict(paths=432, accepted=len(accepted), both_rejected=432 - len(accepted)),
                  scope="Only the index round-trips. Neither index represents the whole program.",
                  comparison="A win is strictly smaller. Saved equals original minus new, including losses.")
    with tempfile.TemporaryDirectory(prefix="bee-index-cost-") as work:
        temp = Path(work)
        require(not any((p / "b.toml").exists() for p in temp.parents), "choose a clean temporary directory")
        frozen = []
        for i, repo in enumerate((REPO, queens)):
            origin, root = plan["sources"][i], temp / str(i)
            COVERAGE["extract"](repo, origin, root)
            for name in origin["files"]:
                key = origin["repository"] + "/" + name
                if key in accepted:
                    frozen.append((key, root / name, accepted[key]))
        require({p[0] for p in frozen} == set(accepted) and len(frozen) == len(accepted), "missing inputs")

        def build(source, target, dest):
            data = VERIFY["run"]([bee, "build", source, "--edition", plan["edition"], "--target", target,
                                  "-o", dest], b"", temp)
            require(not data and dest.is_file(), "invalid build output")
            return dest

        tools = {t: build(REPO / f"bootstrap/bir/{t}.bee", "hive", temp / f"{t}.hive") for t in TOOLS}
        report["tool_hive_sha256"] = {name: digest(file.read_bytes()) for name, file in tools.items()}

        def run(tool, raw):
            return VERIFY["run"]([bee, "run", tools[tool]], raw, temp)

        def queries(comb, index):
            # One request per declaration. Check the reverse closure against a
            # separate graph built directly from the independent Comb walk.
            doc, result = decode(comb), decode(index)
            oracle = VERIFY["oracle"](doc)
            statements = doc["statements"]
            names = [s["name"] for s in statements if s["op"] in ("fn", "let")]
            counts = []
            evidence = bytearray()
            units = ("bytes", "tokens") if tokens else ("bytes",)
            totals = {u: dict(pointers=0, bodies=0, whole_comb=0, bodies_larger_or_equal=0) for u in units}
            entire = size(comb, tokenizer)
            for name in names:
                request = IMPACT["encode"](dict(index=result, changed=[name]))
                got = run("impact", request)
                expected = IMPACT["graph_oracle"](oracle, [name])
                require(canonical(decode(got)) == canonical(expected), f"wrong impact for {name}")
                evidence.extend(got)
                pointers = size(got, tokenizer)
                selected = [statements[i] for i, _, _ in expected["affected"]]
                counts.append(len(selected))
                # Selected statement trees exclude envelope, declarations
                # outside the closure and external context needed to edit them.
                bodies = size(IMPACT["encode"](selected) + b"\n", tokenizer)
                for unit, tally in totals.items():
                    tally["pointers"] += pointers[unit]
                    tally["bodies"] += bodies[unit]
                    tally["whole_comb"] += entire[unit]
                    tally["bodies_larger_or_equal"] += int(bodies[unit] >= entire[unit])
            return dict(count=len(names), statements=len(names) * len(statements),
                        affected=sum(counts), whole_file=counts.count(len(statements)),
                        median_affected=median(counts) if counts else None,
                        max_affected=max(counts, default=None), sha256=digest(evidence), **totals)

        def one(key, source, pin):
            row = dict(path=key, source=size(source.read_bytes(), tokenizer))
            stage = "comb"
            try:
                dest = temp / "input.comb"
                dest.unlink(missing_ok=True)
                comb = build(source, "comb", dest).read_bytes()
                row["comb"] = size(comb, tokenizer)
                require(pin is None or row["comb"]["sha256"] == pin, "pinned Comb changed")
                stage = "index"
                index = run("index", comb)
                row["index"] = size(index, tokenizer)
                require(index.endswith(b"\n") and index.count(b"\n") == 1, "expected one canonical index line")
                stage = "oracle"
                require(canonical(decode(index)) == canonical(VERIFY["oracle"](decode(comb))), "oracle mismatch")
                stage = "compact"
                packed = run("compact", index)
                row["compact"] = size(packed, tokenizer)
                require(decode(packed)["schema"] == "bir.rows/1", "unexpected compact schema")
                stage = "expand"
                require(run("expand", packed) == index, "index bytes changed on expansion")
                stage = "impact"
                row["queries"] = queries(comb, index)
            except (AssertionError, KeyError, ValueError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
                message = str(exc).replace(str(temp), "<work>").replace(str(REPO), "<repo>").replace(str(bee), "bee")
                row["error"] = {"stage": stage, "reason": message[:300]}
            return row

        live = [(name, REPO / name, None) for name in LIVE]
        for group, items in (("frozen", frozen), ("live", live)):
            rows = [one(*args) for args in items]
            report[group] = dict(summary=summarize(rows, tokens), rows=rows)
            for row in rows:
                if "error" in row:
                    print(row["path"], row["error"]["stage"], row["error"]["reason"])
    require(digest(bee.read_bytes()) == bee_hash and all(digest((REPO / name).read_bytes()) == pin
            for name, pin in live_hashes.items()), "compiler or live inputs changed during measurement")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bee", required=True, type=Path)
    parser.add_argument("--queens", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--tokens", action="store_true", help="also count o200k_base tokens with tiktoken")
    args = parser.parse_args()
    require(not args.out.exists(), "use a new report path")
    report = measure(args.bee.resolve(strict=True), args.queens.resolve(strict=True), args.tokens)
    COVERAGE["write_json"](args.out, report)
    summary = {k: report[k]["summary"] for k in ("frozen", "live")}
    print(json.dumps(summary))
    return int(any(s["failed"] for s in summary.values()))


if __name__ == "__main__":
    raise SystemExit(main())
