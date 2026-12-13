"""Cross-check the standalone Bee index with an independent Python graph walk."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EDITION = "0.39-preview"
ORDER = ["stdin.text", "stdin.bytes", "stdin.line", "stdout", "assert", "example_check", "requires", "ensures"]
INPUTS = {"stdin_text": "stdin.text", "stdin_text_preview": "stdin.text",
          "stdin_bytes": "stdin.bytes", "read_line": "stdin.line"}


def oracle(program):
    # Collect lexical references and direct effects, then traverse callees
    # from each root independently of the Bee implementation's propagation.
    records = [{"name": r["name"], "fields": r["fields"]} for r in program.get("records", [])]
    entries = []
    for pos, stmt in enumerate(program["statements"]):
        calls, reads, effects = {}, {}, {}

        def visit(node, scope):
            op = node["op"]
            value = node.get("value")
            args = node.get("operands", [])
            local = set()
            if op == "call":
                calls[args[0]["value"]] = None
                args = args[1:]
            elif op == "name" and value not in scope:
                reads[value] = None
            elif op in ("core", "builtin") and value in INPUTS:
                effects[INPUTS[value]] = None
            elif op in ("bind", "let_expr", "list_comp"):
                local.add(value)
            elif op == "each":
                local.update(value["binders"])
            elif op == "summarize":
                local.add(value["binder"])
            elif op == "history_count":
                local.update([value["past"], value["current"]])
            for i, child in enumerate(args):
                visit(child, scope | local if i else scope)

        parameters = stmt.get("parameters", [])
        scope = {p["name"] for p in parameters}
        for part in ("requires", "expression", "ensures"):
            if part in stmt:
                if part != "expression":
                    effects[part] = None
                visit(stmt[part], scope | {"result"} if part == "ensures" else scope)
        if stmt["op"] in ("assert", "print", "example_check"):
            effects["stdout" if stmt["op"] == "print" else stmt["op"]] = None
        entries.append(dict(index=pos, op=stmt["op"], name=stmt.get("name", stmt.get("target", "")),
                            type=stmt.get("type", stmt.get("expression", {}).get("type", "")),
                            parameters=parameters, api_types=stmt.get("api_types", []),
                            requires=stmt.get("requires"), ensures=stmt.get("ensures"),
                            calls=list(calls), reads=list(reads), direct=list(effects)))
    by_name = {s["name"]: s for s in entries if s["op"] == "fn"}
    for entry in entries:
        found = set(entry["direct"])
        pending, seen = list(entry["calls"]), set()
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            found.update(by_name[name]["direct"])
            pending.extend(by_name[name]["calls"])
        entry["effects"] = [effect for effect in ORDER if effect in found]
    return dict(schema="bir.index", version=1, bir_version=program["version"],
                execution_rules=program["execution_rules"], language_edition=program["language_edition"],
                records=records, statements=entries)


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()


def malformed(source, journal):
    yield b"{"
    yield b"[]"
    yield b"\xff"
    yield source + b"{}"
    valid = json.loads(source)
    for key, value in (("schema", "bee"), ("version", 1), ("version", 3), ("execution_rules", 2),
                       ("language_edition", "unknown"), ("statements", {}), ("modules", {}),
                       ("links", {}), ("foreign_symbols", ["host"]), ("consumer_examples", [1]),
                       ("enums", []), ("legacy_parameter_rules", True)):
        yield encode({**valid, key: value})
    for path, replacement in [
        ((0, "name"), ""), ((1, "name"), "inc"), ((0, "parameters", 0, "type"), ""),
        ((0, "requires", "type"), "Int"), ((0, "ensures", "op"), "native_cabi_v1"),
        ((1, "expression", "operands"), []),
        ((1, "expression", "operands", 0, "op"), "unsupported"),
        ((1, "expression", "operands", 0, "type"), "Text"),
        ((1, "expression", "operands", 0, "operands", 0, "value"), "missing"),
        ((1, "expression", "operands", 0, "operands", 0, "type"), "Text"),
        ((2, "expression", "operands", 0, "value"), "future_input"),
        ((2, "expression", "operands", 0, "foreign"), "host"),
        ((4, "expression", "value"), False),
        ((5, "expression", "value", "binders"), []),
        ((6, "expression"), {"op": "name", "type": "Text", "value": "phrase"}),
        ((7, "expression", "operands", 1, "operands"),
         [{"op": "name", "type": "Function", "value": "recursive"}]),
        ((7, "expression", "operands", 0, "operands", 0, "value"), "unknown"),
        ((7, "op"), "view"),
    ]:
        program = copy.deepcopy(valid)
        location = program["statements"]
        for key in path[:-1]:
            location = location[key]
        location[path[-1]] = replacement
        yield encode(program)
    for row in [["x", "count", None, 1000, None], ["x", "sum", 9, None, None],
                ["x", "future", 1, None, None], ["x", "count"], ["x", "min", 1, None, "invalid"]]:
        document = json.loads(journal)
        fold = next(s["expression"] for s in document["statements"]
                    if s.get("expression", {}).get("op") == "summarize")
        fold["value"]["fields"][0] = row
        yield encode(document)
    yield encode({**valid, "statements": [{"op": "permit"}] * 1025})
    deep = {"op": "literal", "type": "Int", "value": 1}
    for _ in range(129):
        deep = {"op": "neg", "type": "Int", "operands": [deep]}
    yield encode({**valid, "statements": [{"op": "print", "expression": deep}]})


def run(command, payload, cwd, reject=False):
    proc = subprocess.run(command, input=payload, capture_output=True, cwd=cwd,
                          env={"PATH": "", "HOME": str(cwd)}, timeout=30)
    if reject:
        if proc.returncode != 1 or proc.stdout or not proc.stderr.startswith(b"E_") or b"panic" in proc.stderr:
            raise AssertionError((payload[:80], proc.returncode, proc.stdout[:120], proc.stderr[:120]))
    elif proc.returncode != 0 or proc.stderr:
        raise AssertionError((command, proc.returncode, proc.stderr[:300]))
    return proc.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bee", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--page-comb", type=Path, help="optional Queen's Hive 0.38 page engine")
    args = parser.parse_args()
    seed, bee = args.seed.resolve(strict=True), args.bee.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bir-view-") as dirname:
        temp = Path(dirname)

        def build(tool, source, output, target="comb"):
            path = temp / output
            subprocess.run([tool, "build", source, "--edition", EDITION, "--target", target, "-o", path],
                           cwd=temp, check=True, timeout=60, env={"PATH": "", "HOME": dirname})
            return path

        reference = build(seed, HERE / "index.bee", "reference.comb")
        candidate = build(bee, HERE / "index.bee", "index.comb")
        if reference.read_bytes() != candidate.read_bytes():
            raise AssertionError("different index Comb bytes")
        binary = build(bee, HERE / "index.bee", "index", "native")
        inputs = {"index": candidate.read_bytes()}
        for name, source in [("effects", HERE / "effects.bee"), ("quote", HERE.parent / "quote.bee"),
                             ("journal", ROOT / "examples/payment-reconciliation/journal.bee"),
                             ("pollen", ROOT / "design/pollen/compiler.bee"),
                             ("compiler", HERE.parent / "compiler.bee")]:
            inputs[name] = build(seed, source, name + ".comb").read_bytes()
        if args.page_comb:
            inputs["page"] = args.page_comb.read_bytes()
        print("Comb", candidate.stat().st_size, hashlib.sha256(candidate.read_bytes()).hexdigest())
        print("native", binary.stat().st_size)
        for name, data in inputs.items():
            expected = oracle(json.loads(data))
            output = run([binary], data, temp)
            if output != run([seed, "run", reference], data, temp):
                raise AssertionError(f"{name}: mismatching runner outputs")
            if json.loads(output) != expected:
                raise AssertionError(f"{name}: index differs from independent graph traversal")
            elapsed = []
            for _ in range(7):
                start = time.perf_counter_ns()
                repeated = run([binary], data, temp)
                elapsed.append((time.perf_counter_ns() - start) / 1e6)
                if repeated != output:
                    raise AssertionError(f"{name}: nondeterministic index")
            items = expected["statements"]
            print(name, "bytes", len(data), len(output), "statements", len(items),
                  "calls", sum(len(s["calls"]) for s in items), "reads", sum(len(s["reads"]) for s in items),
                  "median_ms", round(statistics.median(elapsed), 3))
        # Object order and escaping can change spelling without changing edges.
        for name in ("effects", "journal", "quote"):
            data = json.loads(inputs[name])
            reordered = json.dumps(data, sort_keys=True, indent=2).encode()
            if json.loads(run([binary], reordered, temp)) != oracle(data):
                raise AssertionError(f"{name}: changing JSON layout changed the index")
        cases = list(malformed(inputs["effects"], inputs["journal"]))
        for case in cases:
            run([binary], case, temp, reject=True)
        print("rejected", len(cases))


if __name__ == "__main__":
    main()
