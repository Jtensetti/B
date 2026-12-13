"""Verify the standalone Bee impact reader with a reverse-edge Python oracle."""
from collections import defaultdict, deque
from copy import deepcopy
import argparse
import hashlib
import json
from pathlib import Path
import random
import statistics
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
EDITION = "0.39-preview"


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()


def graph_oracle(index, changed):
    """Walk reverse adjacency from named declarations to all statement consumers."""
    rows = index["statements"]
    positions = {s["name"]: s["index"] for s in rows if s["op"] in {"fn", "let"}}
    reverse = defaultdict(set)
    for row in rows:
        for dependency in row["calls"] + row["reads"]:
            reverse[positions[dependency]].add(row["index"])
    found = {positions[name] for name in changed}
    pending = deque(found)
    while pending:
        for i in reverse[pending.popleft()]:
            if i not in found:
                found.add(i)
                pending.append(i)
    return dict(schema="bir.impact/1", changed=sorted(changed),
                affected=[[i, rows[i]["op"], rows[i]["name"]] for i in sorted(found)])


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def run(command, data=b"", *, invalid=False):
    result = subprocess.run(command, input=data, capture_output=True, timeout=60)
    if invalid:
        require(result.returncode == 1 and not result.stdout and result.stderr.startswith(b"E_"),
                f"expected rejection on stderr only, got {result.returncode} "
                f"{result.stdout[:120]!r} {result.stderr[:120]!r}")
    else:
        require(result.returncode == 0 and not result.stderr,
                f"{command[0]} failed with {result.returncode} {result.stderr[:180]!r}")
    return result.stdout


def synthetic(template, size, rng=None):
    """Resolved graphs including possible forward references for stress testing."""
    doc = deepcopy(template)
    entries = doc["statements"]
    proto = {s["op"]: s for s in entries}
    kinds = ["fn" for _ in range(size)] if rng is None else [rng.choice(["fn", "let"]) for _ in range(size)]
    rows = []
    for i, op in enumerate(kinds):
        deps = list(range(max(0, i - 1), i)) if rng is None else rng.sample(range(size), rng.randrange(5))
        rows.append(dict(proto[op], index=i, name=f"x{i}",
                         calls=[f"x{j}" for j in deps if kinds[j] == "fn"],
                         reads=[f"x{j}" for j in deps if kinds[j] == "let"]))
    doc["statements"] = rows
    return doc


def malformed(valid):
    yield b"{"
    yield b"null"
    yield b"[]"
    yield encode(valid) + b"{}"
    yield encode({"index": valid["index"]})
    for roots in ([], [""], ["base", "base"], ["unknown"], ["base", "unknown"],
                  ["Pair"], ["Change"], [None], "plus"):
        yield encode({**valid, "changed": roots})
    for key, value in [("schema", "bir"), ("version", 2), ("bir_version", 1),
                       ("execution_rules", 2), ("language_edition", "unknown"),
                       ("records", []), ("enums", []), ("statements", {})]:
        yield encode({**valid, "index": {**valid["index"], key: value}})
    for i, field, value in [
        (2, "index", -1), (3, "index", 2), (3, "index", 100), (3, "name", ""),
        (3, "name", "start"), (3, "name", "Pair"), (5, "op", "future"),
        (4, "calls", ["missing"]), (4, "calls", ["start"]), (4, "calls", ["plus", "plus"]),
        (4, "reads", ["missing"]), (4, "reads", ["plus"]), (4, "reads", ["start", "start"]),
        (0, "calls", ["plus"]), (1, "reads", ["base"]), (9, "name", "extra"),
        (9, "calls", [1]), (9, "reads", None),
    ]:
        broken = deepcopy(valid)
        broken["index"]["statements"][i][field] = value
        yield encode(broken)
    broken = deepcopy(valid)
    del broken["index"]["statements"][3]["calls"]
    yield encode(broken)


def verify(bee, seed, root, work, runs):
    def build(engine, source, name, target="comb"):
        output = work / name
        run([engine, "build", source, "--edition", EDITION, "--target", target, "-o", output])
        return output

    program = HERE / "impact.bee"
    seed_comb = build(seed, program, "impact.seed.comb")
    bee_comb = build(bee, program, "impact.bee.comb")
    require(seed_comb.read_bytes() == bee_comb.read_bytes(), "impact compiler output mismatch")
    native = build(bee, program, "impact", "native")
    reader = build(bee, root / "bootstrap/bir/index.bee", "index", "native")
    report = dict(source_bytes=program.stat().st_size, comb_bytes=seed_comb.stat().st_size,
                  comb_sha256=hashlib.sha256(seed_comb.read_bytes()).hexdigest(),
                  native_bytes=native.stat().st_size, accepted=0, rejected=0, measurements={})

    def check(doc, changed):
        data = encode(dict(index=doc, changed=changed))
        expected = graph_oracle(doc, changed)
        actual = run([native], data)
        require(actual == run([seed, "run", seed_comb], data), f"native and VM disagree on {changed}")
        require(json.loads(actual) == expected, f"incorrect impact for {changed}")
        require(actual.endswith(b"\n") and actual.count(b"\n") == 1, "expected one JSON line")
        report["accepted"] += 1
        return data, actual, expected["affected"]

    docs = {}
    fixtures = {
        "variants": ("bootstrap/bir/variants.bee", [["plus"], ["start"], ["base", "plus"]]),
        "effects": ("bootstrap/bir/effects.bee", [["more"], ["recursive"], ["root"], ["phrase"]]),
        "quote": ("bootstrap/quote.bee", [["cost"], ["rows"], ["cost", "usage"]]),
        "compiler": ("bootstrap/compiler.bee", [["expression"], ["compile"], ["lexChars"]]),
    }
    for name, (path, changes) in fixtures.items():
        raw = build(seed, root / path, name + ".comb").read_bytes()
        indexed = run([reader], raw)
        doc = docs[name] = json.loads(indexed)
        if name == "compiler":
            report["compiler_comb_sha256"] = hashlib.sha256(raw).hexdigest()
            report["compiler_index_sha256"] = hashlib.sha256(indexed).hexdigest()
        for changed in changes:
            data, out, affected = check(doc, changed)
            if name == "compiler":
                times = []
                for _ in range(runs):
                    start = time.perf_counter_ns()
                    again = run([native], data)
                    times.append((time.perf_counter_ns() - start) / 1e6)
                    require(again == out, "nondeterministic output")
                body = json.loads(raw)["statements"]
                selected = [body[i] for i, _, _ in affected]
                report["measurements"][changed[0]] = dict(
                    statements=len(body), affected=len(selected), comb_bytes=len(raw),
                    index_bytes=len(indexed), request_bytes=len(data), output_bytes=len(out),
                    selected_json_bytes=len(encode(selected)), runs=runs,
                    median_ms=round(statistics.median(times), 3))
    base = docs["effects"]
    old = dict(base, language_edition="0.38")
    check(old, ["number"])
    # The same example target can occur many times without declaring another function.
    repeated = deepcopy(base)
    rows = repeated["statements"]
    for _ in range(2):
        rows.append(dict(rows[-1], index=len(rows), op="example_check", name="more",
                         reads=[], calls=["more"], type="Bool", direct=["example_check"],
                         effects=["example_check"]))
    check(repeated, ["inc"])
    cycle = synthetic(base, 6)
    cycle["statements"][0]["calls"] = ["x3"]
    a = check(cycle, ["x1", "x4"])[1]
    b = check(cycle, ["x4", "x1"])[1]
    require(a == b, "root order changed bytes")
    rng = random.Random(20261213)
    for _ in range(12):
        doc = synthetic(base, 38, rng)
        roots = [f"x{i}" for i in rng.sample(range(38), 3)]
        _, first, _ = check(doc, roots)
        for row in doc["statements"]:
            row["calls"].reverse()
            row["reads"].reverse()
        _, second, _ = check(doc, roots[::-1])
        require(first == second, "edge order changed bytes")
    check(synthetic(base, 1024), ["x0"])
    valid = dict(index=docs["variants"], changed=["plus"])
    for case in malformed(valid):
        run([native], case, invalid=True)
        run([seed, "run", seed_comb], case, invalid=True)
        report["rejected"] += 1
    oversized = encode(dict(index=synthetic(base, 1025), changed=["x0"]))
    run([native], oversized, invalid=True)
    run([seed, "run", seed_comb], oversized, invalid=True)
    report["rejected"] += 1
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bee", type=Path, required=True, help="linked self-built Bee driver")
    parser.add_argument("--seed", type=Path, required=True, help="standalone reference bvm")
    parser.add_argument("--root", type=Path, default=HERE.parents[1], help="Bee source root")
    parser.add_argument("--runs", type=int, default=7)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with tempfile.TemporaryDirectory() as work:
        result = verify(args.bee.resolve(strict=True), args.seed.resolve(strict=True),
                        args.root.resolve(strict=True), Path(work), args.runs)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
