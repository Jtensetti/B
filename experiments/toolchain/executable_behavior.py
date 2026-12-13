"""Run trusted, portable, pinned Bee programs and compare separate kinds of evidence."""
import argparse
import ast
from collections import Counter
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
COVERAGE = runpy.run_path(str(HERE / "coverage.py"))
digest = COVERAGE["digest"]
EDITION = ("--edition", "0.39-preview")
STUDY = "experiments/first-try-100/"
TESTS = "tests/native_fixtures/"
FIXTURE = TESTS + "editions/"
PAYMENT = "examples/payment-reconciliation/"
ACCEPTED_SHA256 = "4c808ec05577da5c5e41f332844a385a132752fadca5fb68e62407e15cfc0d10"
PINNED = {
    STUDY + "tasks.py": "8362406c45c7a43933676f203ec290da00a8b3f975daa5809221b474574a639d",
    STUDY + "harness.py": "5b7dac59b205fa87cdeeadde47c819ab75b3174d9cc52d930284cddfbddcdb75",
    PAYMENT + "sample.json": "ab406f72f523868046fc618452fa09e98ac4f0b15882741503bfaf9632a6eab3",
    "tests/test_dynamic_subscript_preview.py": "7f717f5da4b44af3aea9f9349964053592fa08a1a11c902a952c3699373aa697",
    "tests/test_record_update_preview.py": "2c1006da7c9ba4d570953808a566c94e4f90aa2d3532809a4bf8754bd76752a7",
    "tests/test_payment_reconciliation.py": "de8bd247eb1eec7cfe3d2955b60199254cf54cde3946f15b37afb0d6c0fe329e",
    "tests/test_dict_membership_preview.py": "1e1b7dd5310f0fe3023576f2a77c21a9ccc8ef76ff2cec3a3630f8538e96ae8d",
    "tests/test_numeric_scope_preview.py": "373b4c5175c80226b0edd6597006cdb604b621054b172c1cffc7ab04b682009b",
    "tests/test_lexical_contract_preview.py": "e0935e854856d0e21ed50bb3ed1c8007a0e39b1d13c1b26c956b8e1c967f9df1",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def published(commit):
    def read(name):
        raw = subprocess.check_output(["git", "-C", REPO, "show", f"{commit}:{name}"])
        require(digest(raw) == PINNED[name], f"unexpected study data in {name}")
        return raw.decode()

    # Pin the scoring policy and original tests without executing historical Python.
    inputs = {path: read(path) for path in PINNED}
    spec = ast.parse(inputs[STUDY + "tasks.py"])
    cls = next(n for n in spec.body if isinstance(n, ast.ClassDef) and n.name == "TaskSpec")
    default = next(ast.literal_eval(n.value) for n in cls.body
                   if isinstance(n, ast.AnnAssign) and n.target.id == "stdin_text")
    tasks = {}
    for call in ast.walk(spec):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "TaskSpec"):
            continue
        name, domain = (ast.literal_eval(a) for a in call.args[:2])
        if domain in ("A", "B"):
            fields = {k.arg: ast.literal_eval(k.value) for k in call.keywords
                      if k.arg in ("expected_stdout", "stdin_text")}
            require(name not in tasks, "duplicate task")
            tasks[name] = (fields.get("stdin_text", default), fields["expected_stdout"])
    require(len(tasks) == 50, "missing historical task")
    return tasks, inputs[PAYMENT + "sample.json"]


def study_match(actual, expected):
    def lines(text):
        return [s.strip() for s in text.strip().splitlines()]
    a, e = lines(actual), lines(expected)
    return len(a) == len(e) and all(x == y or (re.fullmatch(r"-?\d+\.0", y) and x == y[:-2])
                                    for x, y in zip(a, e))


def case(kind, expected, data="", check="exact"):
    return {"kind": kind, "expected": expected,
            "stdin": data if isinstance(data, str) else json.dumps(data), "check": check}


def payments(sample):
    maximum = 10**12
    refund = dict(kind="refund", amount_ore=maximum, control_ore=-maximum, manual=True)
    yield case("published", dict(rows=3, sale_count=2, sale_ore=17500, refund_count=1,
                                refund_ore=2500, manual_count=1, net_ore=15000), sample, "json")
    yield case("published", dict(rows=0, sale_count=0, sale_ore=0, refund_count=0,
                                refund_ore=0, manual_count=0, net_ore=0), [], "json")
    yield case("published", dict(rows=1, sale_count=0, sale_ore=0, refund_count=1,
                                refund_ore=maximum, manual_count=1, net_ore=-maximum), [refund], "json")
    for kinds in (("sale", "refund"), ("sale", "sale"), ("refund", "refund")):
        batch = [dict(kind=k, amount_ore=v, control_ore=(v if k == "sale" else -v) + delta, manual=False)
                 for k, v, delta in zip(kinds, (12500, 2500), (1, -1))]
        yield case("published", "E_ASSERT:", batch, "error")
    sale = dict(kind="sale", amount_ore=2500, control_ore=2500, manual=False)
    for change, error in ((dict(amount_ore=maximum + 1, control_ore=maximum + 1), "E_ASSERT:"),
                          (dict(amount_ore=0, control_ore=0), "E_ASSERT:"), (dict(kind="transfer"), "E_ASSERT:"),
                          (dict(amount_ore=True), "E_TYPE:"), (dict(manual=1), "E_TYPE:")):
        yield case("published", error, [sale, {**sale, **change}], "error")
    yield case("published", "E_VALUE:", sample.rstrip()[:-1], "error")


def cases(tasks, sample):
    checks = {f"{STUDY}submissions/b/{k}/solution.bee": [case("first_try", answer, data, "study")]
              for k, (data, answer) in tasks.items()}
    for name, result in {
        FIXTURE + "dictionary-keys-export-039-preview.bee": "False\nTrue\n",
        TESTS + "preview_lexical_contract.bee": "3.0\n",
        TESTS + "preview_pure_shadow.bee": "4\nkept\n",
    }.items():
        checks[name] = [case("published", result)]
    for name, good, bad, required in (
            ("list-index", {"0": "left", "-1": "right", "8": "missing"}, ['"0"', "true", "null", "0.5"], "int"),
            ("dict-key", {'"17"': "paid", '"closed"': "unknown"}, ["17", "false", "null", "[]"], "text")):
        checks[FIXTURE + "dynamic-" + name + "-039-preview.bee"] = [
            *(case("published", y + "\n", x) for x, y in good.items()),
            *(case("published", "expected " + required, x, "error") for x in bad)]
    invoice = ('{"number": 9007199254740993, "tags": ["old"], "paid": 0.0, "fee": null}\n'
               '{"number": 9007199254740993, "tags": ["new"], "paid": 25.0, "fee": 7.0}\n25.0\n7.0\n')
    checks[FIXTURE + "invoice-record-update-039.bee"] = [
        case("published", invoice, '["new"]\n'), case("published", "expected text", "[1]\n", "error")]
    checks[PAYMENT + "journal.bee"] = list(payments(sample))

    for name, expected in {
        "examples/also/booking.bee": "100\n7\nbuyer\n",
        "examples/ask/booking.bee": "110\n7\nbuyer\n",
        "examples/bee038/names.bee": "90\n3\n10\ncomb, hive, nectar\nTrue\n",
        "examples/bee038/receipt.bee": '["bee", "comb", "hive"]\n7\n2\n',
        "examples/bee038/round.bee": "3\n10\n",
        "examples/contracts.bee": "42\n",
        "examples/handoffs/dispatch.bee": "standard\n",
        "examples/learn/biljett.bee": "20\n110\n",
        "examples/learn/shop.bee": "210\n590\n",
        "examples/learn/tickets.bee": "10\n110\n",
        "experiments/bpack/fixtures/calc.bee": "42\n",
    }.items():
        checks[name] = [case("authored", expected)]
    checks["bootstrap/quote.bee"] = [case("authored", "[69,45]\n114\n", "3,5\n7,2\n")]
    checks["bootstrap/compiler.bee"] = [case("authored", {"error": "E_NAME", "line": 2},
                                             "print 1\nprint missing\n", "json")]
    checks["experiments/self-compile/generate.bee"] = [case("shape", 128, "0\n", "generation")]
    for name in ("rollup", "rollup-summary"):
        amounts = [("settled", 120), ("pending", 1), ("settled", 80)]
        entries = [dict(amount_cents=n, status=s) for s, n in amounts]
        expected = dict(rows=3, settled_count=2, settled_cents=200, pending_count=1, pending_cents=1)
        checks[f"experiments/bee-rust-replacement/{name}.bee"] = [
            case("authored", expected, entries, "json"),
            case("authored", "E_ASSERT:", [dict(status="stale", amount_cents=5)], "error")]
    checks["experiments/stream-ledger/journal.bee"] = [
        case("authored", checks[PAYMENT + "journal.bee"][0]["expected"], sample, "json"),
        case("authored", "E_ASSERT:", [dict(kind="sale", amount_ore=80, control_ore=81, manual=False)], "error")]
    tabs = [dict(title="Projekt", address="hive:home"), dict(title="Måne", address="hive:keys")]
    checks["engine/commands.bee"] = [
        case("authored", [dict(action="open", label="example.org", detail="Öppna adress",
                               target="https://example.org", index=-1)], dict(query="example.org", tabs=[]), "json"),
        case("authored", [dict(action="tab", label="Måne", detail="hive:keys", target="", index=1)],
             dict(query="@måne", tabs=tabs), "json"),
        case("authored", [], dict(query="@saknas", tabs=tabs), "json")]
    return checks


def probes():
    """New spot checks, never counted as independent historical answers."""
    functions = {
        "b_lang/truths/calendar": ('days_in_month("feb", 1900)', 28),
        "b_lang/truths/currencies": ('currency_name("SEK")', "Swedish krona"),
        "b_lang/truths/kalender": ('dagar_i_månad("februari", 2000)', 29),
        "examples/conservation": ("accounted(2, 8)", 10),
        "examples/conservation-modular": ("accounted(1, 3)", 4),
        "examples/for-models/change": ('ticket(true, "sun")', 0),
        "examples/intent/compact": ("gap(0)", 2),
        "examples/intent/layout": ("gap(0)", 1),
        "examples/mechanics/flight": ("descent_speed(7)", 4),
        "examples/mechanics/rebound": ("descent_speed(4)", 1),
        "examples/registers/dispatch": ("route(3)", "priority"),
        "examples/registers/displacement": ("displacement(3, 8, 1)", 6),
        "examples/revisions/count-positive": ("total_with_reserve(0)", 11),
        "examples/revisions/count-zero": ("total_with_reserve(0)", 10),
        "tests/native_fixtures/editions/library": ("tariff(7)", 14),
        "tests/native_fixtures/preview_scaled_module": ("fee(6 kg)", 8),
        "engine/layout": ("prefix_ends([2, 1, 3, 8], 1)", [2, 3, 6, 14]),
    }
    experiments = {
        "change-pilot/billing": ("carry(23, 4)", 3),
        "change-pilot/guarded-count": ("carry(23, 0)", 23),
        "collection-reductions/first-use/ledger": ('net({"gross": 71, "tare": 9})', 62),
        "collection-reductions/profile": ("profile([8, -3, 0])", dict(n=3, net=5, early=1, lo=-3, hi=8)),
        "contract-pilot/ledger/program": ("balance(2, 3)", 6),
        "contract-pilot/spacing/program": ("gap(6)", 7),
        "executable-changes/booking": ('total(true, "sat", 270)', 270),
        "executable-changes/readings": ('integrated("probe", "setup", 9, 3)', 3),
        "first-pass/pagination/program": ("stop(3, 0)", 16),
        "first-pass/presses/program": ("slow(8, 5, 1)", 3),
        "handoff-pilot/submissions/cinder-1": ("signal(2, 3)", 8),
        "handoff-pilot/submissions/linnet-1": ("shade(6)", 3),
        "law-pilot/sequencer": ("calibrated(-12)", -25),
        "ordered-history/patterns": ("late_pairs([2, 3, -1, 4, 5, 6])", 3),
        "register-pilot/availability/submissions/routing-1": ("lane(-2)", 8),
        "register-pilot/submissions/sampler-1": ("sample(1, 2)", 30),
        "subtitle-maintenance/overlap": ("flag(80, 320)", 0),
        "subtitle-maintenance/rev1": ("classify(50, 1050, 100, 0, 4, false)", "overlap"),
        "subtitle-maintenance/rev2": ("classify(50, 1050, 100, 0, 4, false)", "ok"),
        "subtitle-maintenance/first-submit/rev2": ("classify(50, 1050, 100, 0, 4, false)", "ok"),
    }
    for style in ("conditional", "table"):
        experiments["register-pilot/routing/" + style] = ("lane(5)", 1)
        experiments["register-pilot/sampler/" + style] = ("sample(17, 3)", 3)
    for i in range(1, 4):
        experiments[f"register-pilot/submissions/routing-{i}"] = ("lane(5)", 4)
    functions.update({"experiments/" + k: v for k, v in experiments.items()})
    return {k + ".bee": v for k, v in functions.items()}


def evaluate(run, test):
    want, check = test["expected"], test["check"]
    if check == "error":
        reason = run.stderr.decode("utf8", "replace")
        found = reason.startswith(want) if want.startswith("E_") else want in reason.lower()
        return (run.returncode == 1 and not run.stdout and found and reason.startswith("E_")
                and "panic:" not in reason and "interface conversion" not in reason)
    if run.returncode or run.stderr:
        return False
    actual = run.stdout.decode()
    if check == "study":
        return study_match(actual, want)
    if check == "json":
        return json.dumps(json.loads(actual), sort_keys=True) == json.dumps(want, sort_keys=True)
    if check == "generation":
        return len(actual.splitlines()) == want and all(x.startswith("print ") for x in actual.splitlines())
    return actual == want


def execute(root, name, engine, bee, expected, checks, probe, work):
    def invoke(*args, data=b"", build=True):
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        with tempfile.TemporaryDirectory(dir=work) as private:
            env.update(PATH="", NO_EMOJI="1", HOME=private, USERPROFILE=private, TMPDIR=private,
                       TMP=private, TEMP=private, BPACK_CACHE=str(Path(private) / "cache"))
            run = subprocess.run(args, cwd=root if build else private, env=env, input=data,
                                 capture_output=True, timeout=30)
        if build:
            require(not (run.returncode or run.stdout or run.stderr),
                    f"build failed: {run.stderr[:180]!r}")
        return run

    source = (root / name).read_text(encoding="utf-8")
    # Only the pinned pure set is eligible, with standard console I/O.
    require(not re.search(r"(?m)^\s*(use|adopt|import)\b", source), "foreign or imported source")
    require(all(line.strip() == "permit [console]" for line in
                re.findall(r"(?m)^\s*permit[^\n]*", source)), "additional capability")
    comb, original, hive = work / "bee.comb", work / "seed.comb", work / "bee.hive"
    for tool, output in ((engine, original), (bee, comb)):
        invoke(tool, "build", name, *EDITION, "--target", "comb", "-o", output)
        require(digest(output.read_bytes()) == expected, "compiler output differs from pinned Comb")
    require(comb.read_bytes() == original.read_bytes(), "compiler byte mismatch")
    invoke(engine, "check", comb)
    doc = json.loads(comb.read_bytes())
    require(not doc.get("modules") and not doc.get("links"), "linked source is outside the pure set")
    invoke(bee, "build", name, *EDITION, "--target", "hive", "-o", hive)
    pin = digest(hive.read_bytes())
    results = []
    for c in checks:
        payload = c["stdin"].encode()
        seed = invoke(engine, "run", original, data=payload, build=False)
        app = invoke(bee, "run", "--expect-sha256", pin, hive, data=payload, build=False)
        same = (seed.returncode, seed.stdout, seed.stderr) == (app.returncode, app.stdout, app.stderr)
        passed = evaluate(app, c)
        result = dict(kind=c["kind"], check=c["check"], stdin_sha256=digest(payload), exit=app.returncode,
                      stdout_sha256=digest(app.stdout), stderr_sha256=digest(app.stderr),
                      same_execution=same, passed=passed)
        if c["check"] == "study":
            result["byte_exact"] = app.stdout == c["expected"].encode()
        if not passed or not same:
            result.update(stdout=app.stdout[:200].decode(errors="replace"),
                          stderr=app.stderr[:200].decode(errors="replace"), expected=c["expected"])
        results.append(result)
    row = dict(comb_sha256=expected, hive_sha256=pin, cases=results)
    if probe:
        call, answer = probe
        # The client links only the candidate's exact, already checked pure Comb.
        client, linked = work / "client.bee", work / "client.comb"
        client.write_bytes(f"print write_json(subject.{call})\n".encode())
        invoke(engine, "build", client, *EDITION, "--library", f"subject={comb}", "--target", "comb", "-o", linked)
        run = invoke(engine, "run", linked, build=False)
        row["probe"] = dict(call=call, expected=answer, output=run.stdout.decode().strip(),
                            passed=evaluate(run, case("probe", answer, check="json")))
    return row


def collect(engine, bee, queens):
    seed_hash, candidate_hash = digest(engine.read_bytes()), digest(bee.read_bytes())
    plan_bytes = (HERE / "corpus.json").read_bytes().replace(b"\r\n", b"\n")
    require(digest(plan_bytes) == COVERAGE["PLAN_SHA256"], "unexpected corpus")
    plan = json.loads(plan_bytes)
    raw = (HERE / "checkpoint.json").read_bytes()
    checkpoint = json.loads(raw, object_pairs_hook=COVERAGE["unique_keys"])
    require(checkpoint["scope"] == "full" and checkpoint["corpus_sha256"] == digest(plan_bytes), "wrong checkpoint")
    pairs = checkpoint["outcomes"]
    keys = {s["repository"] + "/" + p for s in plan["sources"] for p in s["files"] if p.endswith(".bee")}
    require(keys == set(pairs) and len(keys) == 432, "incomplete checkpoint")
    accepted = {k: v[0] for k, v in pairs.items() if not v[0].startswith("E_")}
    require(len(accepted) == 103 and digest(json.dumps(accepted, sort_keys=True).encode()) == ACCEPTED_SHA256,
            "unexpected reference population or Comb digests")
    answers = cases(*published(plan["sources"][0]["commit"]))
    calls = probes()
    rows = []
    with tempfile.TemporaryDirectory(prefix="bee-behavior-") as work:
        base = Path(work)
        require(not any((p / "b.toml").exists() for p in base.parents), "choose a clean temporary directory")
        for i, repo in enumerate((REPO, queens)):
            origin, root = plan["sources"][i], base / str(i)
            COVERAGE["extract"](repo, origin, root)
            for name in origin["files"]:
                key = origin["repository"] + "/" + name
                if key not in accepted:
                    continue
                try:
                    checks = answers.get(name)
                    if checks is None:
                        require(name in calls or name == "b_lang/truths/physics.bee", "unclassified path")
                        checks = [case("smoke", "")]
                    with tempfile.TemporaryDirectory(dir=base) as temp:
                        row = execute(root, name, engine, bee, accepted[key], checks, calls.get(name), Path(temp))
                except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                    row = {"error": str(exc).replace(str(base), "<work>")[:260]}
                rows.append(dict(path=key, **row))
    require(len(rows) == len(accepted), "incomplete run")
    require((seed_hash, candidate_hash) == (digest(engine.read_bytes()), digest(bee.read_bytes())),
            "executable changed during measurement")
    trials = [c for r in rows for c in r.get("cases", [])]
    modules = [r["probe"] for r in rows if "probe" in r]
    stats = dict(paths=len(rows), errors=sum("error" in r for r in rows), direct=len(trials),
                 same_execution=sum(c["same_execution"] for c in trials),
                 cases=dict(Counter(c["kind"] for c in trials)), failed=sum(not c["passed"] for c in trials),
                 study_byte_exact=sum(c.get("byte_exact", False) for c in trials),
                 refusals=sum(c["check"] == "error" for c in trials),
                 function_probes=len(modules), failed_probes=sum(not c["passed"] for c in modules))
    return dict(corpus_sha256=digest(plan_bytes), checkpoint_sha256=digest(raw), accepted_sha256=ACCEPTED_SHA256,
                engine_sha256=seed_hash, bee_sha256=candidate_hash,
                historical_data=PINNED, summary=stats, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--bee", required=True, type=Path)
    parser.add_argument("--queens", type=Path, default=REPO.parent / "queens-hive")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    require(not args.out.exists(), "choose a new report path")
    report = collect(args.engine.resolve(strict=True), args.bee.resolve(strict=True), args.queens)
    COVERAGE["write_json"](args.out, report)
    stats = report["summary"]
    print(json.dumps(stats))
    return int(bool(stats["errors"] or stats["failed"] or stats["failed_probes"]
                    or stats["same_execution"] != stats["direct"] or stats["study_byte_exact"] != 33
                    or stats["function_probes"] != 44 or stats["cases"].get("published") != 30))


if __name__ == "__main__":
    raise SystemExit(main())
