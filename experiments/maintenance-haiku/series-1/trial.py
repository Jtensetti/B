"""One fixed maintenance series. The API client and held-out oracle live outside solver containers."""
import argparse
import copy
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import urllib.request
from datetime import date
from pathlib import Path

from cases import TASKS

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
MODEL = "claude-haiku-4-5-20251001"
ARCHIVE = "e747a18d4ae297c143acbddee664f4421118f034"
SOURCE = {"dispatch": "task-a", "roster": "task-b", "stock": "task-c"}
ENTRY = {"b": "main.bee", "py": "main.py", "ts": "main.ts", "cs": "app/Program.cs",
         "go": "main.go", "rs": "src/main.rs"}
sys.path.insert(0, str(REPO / "experiments" / "sibling"))
from checks import CHECK as LEGACY_CHECK, RUN

CHECK = dict(LEGACY_CHECK, ts=["tsc", "--strict", "--noEmit", "--types", "node", "--target", "ES2022",
                             "--module", "esnext", "--moduleResolution", "bundler", "main.ts"])

CHANGES = json.loads((HERE / "changes.json").read_text())
PUBLIC_SEED = 1
HIDDEN_SEEDS = (2, 3, 5, 6, 8, 10)
COMMAND = {"py": ["python", "main.py"], **{k: v for k, v in RUN.items() if k != "py"}}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def request(endpoint, body=None):
    req = urllib.request.Request("https://api.anthropic.com/v1/" + endpoint,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                                          "anthropic-version": "2023-06-01", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=360) as response:
        return json.load(response)


def files_at(path):
    names = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", ARCHIVE, path], cwd=REPO, text=True)
    for name in names.splitlines():
        yield Path(name).relative_to(path), subprocess.check_output(["git", "show", f"{ARCHIVE}:{name}"], cwd=REPO)


def starter(task, lang, root):
    base = "experiments/sibling/" + SOURCE[task]
    submitted = ("in-session/" if task == "stock" else "") + "solutions/" + lang + "1"
    files = {Path("libs") / n: data for n, data in files_at(base + "/libs")}
    for name, data in files_at(base + "/" + submitted):
        if (name.parts[0] != "libs" and name.suffix in
            {".bee", ".py", ".ts", ".cs", ".csproj", ".rs", ".toml", ".go", ".mod", ".lock", ".js", ".ini"}
                and not (name.suffix == ".bee" and name.name != "main.bee")):
            files[name] = data
    for name, data in files.items():
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    intake = root / ".intake"
    (intake / "go").mkdir(parents=True)
    for name in ("intake.py", "resolve.cjs"):
        (intake / name).write_bytes((HERE / name).read_bytes())
    date_module = "experiments/sibling/task-c/libs/weeks/dates.py"
    (intake / "dates.py").write_bytes(subprocess.check_output(["git", "show", ARCHIVE + ":" + date_module], cwd=REPO))
    library, function = {"dispatch": ("tariff", "Zone"), "roster": ("hours", "Parse"),
                         "stock": ("leadtime", "Days")}[task]
    module = (root / "libs" / library / "go.mod").read_text().split()[1]
    (intake / "go" / "go.mod").write_text(
        f"module intake\n\ngo 1.24\n\nrequire {module} v0.0.0\nreplace {module} => ../../libs/{library}\n")
    provider = (HERE / "provider.go.tmpl").read_text().replace("PROVIDER_MODULE", module)
    (intake / "go" / "main.go").write_text(provider.replace("PROVIDER_FUNCTION", function))
    if not (root / ENTRY[lang]).is_file():
        raise ValueError(f"{task}/{lang}: missing maintained program")


def upgrade(root, task):
    releases = HERE / "providers-v2" / task
    changed = {}
    for path in sorted(releases.rglob("*")):
        if path.is_file():
            name = path.relative_to(releases)
            installed = root / "libs" / name
            if not installed.is_file() or installed.read_bytes() == path.read_bytes():
                raise ValueError(f"{name}: replacement must change a pinned, installed provider")
            installed.write_bytes(path.read_bytes())
            changed[name.as_posix()] = installed.read_text()
    if not changed:
        raise ValueError(f"{task}: missing registered provider upgrade")
    return changed


def inbound(task, feed, stage=0):
    feed = copy.deepcopy(feed)
    origin = date(2027, 1, 1)
    if task == "dispatch":
        for row in feed["orders"]:
            row["carrierDestinations"] = ["NO" if stage >= 3 else "unsupported", row.pop("country")]
            row["catalogLabel"] = "_" + row.pop("product")
    elif task == "roster":
        for row in feed["shifts"]:
            row["timeReadings"] = ["0009:45" if stage >= 3 else "not a duration", row.pop("hours")]
        for row in feed["employees"]:
            row["contractTag"] = "v" + row.pop("contract")
    else:
        for item in feed["items"]:
            item["supplierOffers"] = ["Textil Partner" if stage >= 3 else "unrecognised supplier", item.pop("supplier")]
        for row in feed["sales"]:
            row["articleLabel"] = "_" + row.pop("sku")
    dated = {"dispatch": "orders", "roster": "shifts", "stock": "sales"}[task]
    for row in feed[dated]:
        row["dateOffset"] = [str(origin), (date.fromisoformat(row.pop("date")) - origin).days]
    return feed


def service(task, lang):
    return ["python", ".intake/intake.py", task, *COMMAND[lang]]


def equal(got, expected, field=""):
    if isinstance(expected, dict):
        return isinstance(got, dict) and got.keys() == expected.keys() and all(
            equal(got[key], value, key) for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(got, list) and len(got) == len(expected) and all(equal(a, b) for a, b in zip(got, expected))
    if type(expected) in (float, int):
        tolerance = .02 if field in {"price", "gross", "net", "pension"} else 1e-8
        return type(got) in (float, int) and math.isfinite(got) and abs(got - expected) <= tolerance
    return type(got) is type(expected) and got == expected


def dock(root, image, cmd, payload=None, *, include_npm=True):
    args = ["docker", "run", "--rm", "-i", "--network", "none", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--pids-limit", "512", "--cpus", "2",
            "--memory", "6g", "--user", f"{os.getuid()}:{os.getgid()}",
            "-e", "HOME=/tmp/home", "-e", "GOTOOLCHAIN=local", "-e", "CARGO_NET_OFFLINE=true",
            "-e", "MYPYPATH=/work/libs/weeks:/work/libs/payroll", "-v", f"{root}:/starter:ro",
            "--tmpfs", "/work:rw,exec,mode=1777,size=3g", "-w", "/work", image,
            "sh", "-ec",
            'mkdir -p "$HOME/.cache" "$HOME/.cargo"; cp -r /opt/seed-cache "$HOME/.cache/b"; '
            'mkdir -p "$HOME/.nuget/NuGet"; cp -R /opt/nuget-seed "$HOME/.nuget/packages"; '
            'printf "%s\\n" "<configuration><packageSources><clear/></packageSources></configuration>" > "$HOME/.nuget/NuGet/NuGet.Config"; '
            'cp -r /opt/cargo-cache/registry "$HOME/.cargo/"; cp -R /starter/. /work/; '
            + ('ln -s /opt/deps/node_modules /work/node_modules; ' if include_npm else '')
            + 'exec "$@"', "sh", *cmd]
    try:
        p = subprocess.run(args, input=payload, capture_output=True, timeout=280)
        if p.returncode in (125, 126, 127):
            raise RuntimeError(f"container/tool unavailable: exit {p.returncode}")
        return p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return 124, "", "program or compiler exceeded 280s"


def public_check(root, image, task, lang, stage):
    code, stdout, stderr = dock(root, image, CHECK[lang])
    if code:
        return False, ("Static check failed:\n" + stdout + stderr)[-5000:]
    feed, expected = TASKS[task](stage, PUBLIC_SEED)
    code, stdout, stderr = dock(root, image, service(task, lang), json.dumps(inbound(task, feed, stage)).encode() + b"\n")
    try:
        got = json.loads(stdout.splitlines()[-1])
    except (IndexError, ValueError):
        got = None
    if code or not equal(got, expected):
        return False, ("Public smoke failed; input %s; expected %s; received %s; stderr %s" %
                       (json.dumps(feed), json.dumps(expected), stdout, stderr))[-7000:]
    return True, "Static check and public example passed."


def intake_preflight(root, image, task):
    feed, _ = TASKS[task](0, PUBLIC_SEED)
    payload = json.dumps(inbound(task, feed)).encode()
    echo = ["python", ".intake/intake.py", task, "python", "-c",
            "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"]
    code, stdout, stderr = dock(root, image, echo, payload)
    if code or json.loads(stdout) != feed:
        raise ValueError(f"{task}: decoded public input differs or provider failed: {stderr}")
    library = {"dispatch": "tariff", "roster": "hours", "stock": "leadtime"}[task]
    paths = {"Go": root / "libs" / library / "go.mod", "Python": root / ".intake" / "dates.py", "npm": None}
    for ecosystem, path in paths.items():
        if path is not None:
            original = path.read_bytes()
            path.unlink()
        try:
            code, _, _ = dock(root, image, echo, payload, include_npm=ecosystem != "npm")
            if code == 0:
                raise ValueError(f"{task}: removing {ecosystem} still accepted the public input")
        finally:
            if path is not None:
                path.write_bytes(original)

    replacement_input = json.dumps(inbound(task, feed, 3)).encode()
    code, old_stdout, _ = dock(root, image, echo, replacement_input)
    if code or json.loads(old_stdout) == feed:
        raise ValueError(f"{task}: previous provider did not distinguish the new published import example")
    # Use a disposable staging directory so the subsequent public starter preflight runs against v1.
    with tempfile.TemporaryDirectory() as d:
        upgraded = Path(d)
        starter(task, "b", upgraded)
        upgrade(upgraded, task)
        code, new_stdout, _ = dock(upgraded, image, echo, replacement_input)
        if code or json.loads(new_stdout) != feed:
            raise ValueError(f"{task}: new provider did not restore the normalized import")


def edits(root, allowed, reply):
    blocks = [c["text"] for c in reply["content"] if c.get("type") == "text"]
    parsed = json.loads("".join(blocks))
    current = {}
    if not isinstance(parsed, dict) or not isinstance(parsed.get("edits"), list):
        raise ValueError("expected edits array")
    for item in parsed["edits"]:
        name, old, new = (item[key] for key in ("file", "old", "new"))
        if name not in allowed or not isinstance(old, str) or not old or not isinstance(new, str):
            raise ValueError("unknown editable source or invalid text replacement")
        content = current.get(name, (root / name).read_text())
        if content.count(old) != 1:
            raise ValueError(f"substring must occur exactly once in {name}")
        current[name] = content.replace(old, new, 1)
    for name, value in current.items():
        (root / name).write_text(value)


def sources(root):
    # Include source and bridges; exclude generated outputs, read-only providers, and all host files.
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob("*"))
            if p.is_file() and p.suffix in {".cs", ".rs", ".ts", ".py", ".go", ".bee", ".js"}
            and p.relative_to(root).parts[0] not in {"libs", ".intake"}}


def provider_usage(reply):
    response_id = reply.get("id")
    tokens = reply.get("usage", {}).get("output_tokens")
    if (reply.get("model") != MODEL or not isinstance(response_id, str) or not response_id
            or type(tokens) is not int or tokens < 0):
        raise ValueError("unregistered model or missing provider token usage")
    return response_id, tokens


def solve(task, lang, replica, out, image):
    out.mkdir(parents=True, exist_ok=False)
    root = out / "project"
    root.mkdir()
    starter(task, lang, root)
    owned = sources(root)
    history = []
    ledger = []
    for stage, change in enumerate(CHANGES[task], 1):
        new_sources = upgrade(root, task) if stage == 3 else {}
        context = "Maintain the existing program. Preserve earlier behaviour unless this change overrides it."
        if stage == 1:
            context += (" The following source files are editable. Package code under libs is maintained upstream.\n"
                        + json.dumps(owned) + "\nPinned library sources:\n" + json.dumps({
                            str(p.relative_to(root)): p.read_text() for p in sorted((root / "libs").rglob("*"))
                            if p.is_file() and p.suffix in {".cs", ".rs", ".py", ".go"}}))
            context += (" The immutable import service resolves carrier/supplier alternatives or hours using Go, "
                        "matches product/SKU labels or normalizes contract tags using npm, and uses the Python "
                        "calendar provider to decode dates. Your program receives the normalized data shape shown "
                        "in its existing source. Its five changes apply to the policy after import.")
            if lang == "b":
                context += "\n" + subprocess.check_output(["git", "show", ARCHIVE + ":docs/for-models.md"], cwd=REPO, text=True)
        if new_sources:
            context += "\nInstalled replacement source files: " + json.dumps(new_sources)
        history.append({"role": "user", "content": context + "\nChange: " + change})
        for turn in range(2):
            settings = {
                "model": MODEL, "max_tokens": 8192, "temperature": 0.6,
                "system": ('Respond only with JSON {"edits":[{"file":"relative/path","old":"unique literal",'
                           '"new":"replacement"}]}. Edits are applied in sequence, atomically. Use [] for no changes. '
                           'The common limit is two replies per change. You receive public feedback after the first.'),
            }
            write_json(out / f"request-{stage}-{turn+1}.json", {**settings, "messages": history})
            raw = request("messages", {**settings, "messages": history})
            write_json(out / f"response-{stage}-{turn+1}.json", raw)
            ledger.append(provider_usage(raw))
            history.append({"role": "assistant", "content": raw["content"]})
            try:
                edits(root, owned, raw)
                passed, feedback = public_check(root, image, task, lang, stage)
            except (ValueError, KeyError, TypeError) as exc:
                passed, feedback = False, "Edit rejected: " + str(exc)
            if passed or turn == 1:
                break
            history.append({"role": "user", "content": feedback + " Make the final repair for this change."})
        # The grader only receives immutable snapshots after every solver has finished.
        write_json(out / f"snapshot-{stage}.json", {name: (root / name).read_text() for name in owned})
    write_json(out / "completed.json", {"task": task, "language": lang, "replica": replica, "ledger": ledger})


def score_one(sessions, image, task, lang, n):
    observations = []
    seen = set()
    base = sessions / f"{task}-{lang}-{n}"
    result = json.loads((base / "completed.json").read_text())
    if (result["task"], result["language"], result["replica"]) != (task, lang, n):
        raise ValueError("solver identity mismatch")
    turns = sorted(base.glob("response-*.json"))
    journal = []
    for p in turns:
        r = json.loads(p.read_text())
        response_id, output_tokens = provider_usage(r)
        if response_id in seen:
            raise ValueError("reused provider response")
        seen.add(response_id)
        journal.append([response_id, output_tokens])
    for stage in range(1, 6):
        if not (base / f"response-{stage}-1.json").is_file():
            raise ValueError("missing provider response for a stage")
    if result["ledger"] != journal:
        raise ValueError("provider ledger mismatch")
    tokens = sum(tokens for _, tokens in journal)
    for stage in range(1, 6):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            starter(task, lang, root)
            if stage >= 3:
                upgrade(root, task)
            snapshot = json.loads((base / f"snapshot-{stage}.json").read_text())
            if sources(root).keys() != snapshot.keys():
                raise ValueError("unexpected snapshot paths")
            for path, code in snapshot.items():
                (root / path).write_text(code)
            static, check_stdout, check_stderr = dock(root, image, CHECK[lang])
            wrong = []
            failures = []
            for seed in HIDDEN_SEEDS:
                feed, expect = TASKS[task](stage, seed)
                actual = None
                code, err = None, ""
                if not static:
                    code, text, err = dock(root, image, service(task, lang), json.dumps(inbound(task, feed, stage)).encode() + b"\n")
                    if not code and text.splitlines():
                        try:
                            actual = json.loads(text.splitlines()[-1])
                        except ValueError:
                            pass
                if not equal(actual, expect):
                    wrong.append(seed)
                    failures.append({"seed": seed, "expected": expect, "actual": actual,
                                     "exit": code, "stderr": err[-3000:]})
            observations.append(dict(task=task, language=lang, replica=n, stage=stage,
                                     static_exit=static, wrong=wrong, failures=failures,
                                     check_diagnostic=(check_stdout + check_stderr)[-3000:] if static else ""))

    return {"task": task, "language": lang, "replica": n, "ids": sorted(seen), "tokens": tokens,
            "observations": observations}


def aggregate(sessions):
    totals = {lang: {"errors": 0, "tokens": 0, "cases": 0} for lang in ENTRY}
    seen = set()
    observations = []
    for task in TASKS:
        for lang in ENTRY:
            for n in range(1, 4):
                record = json.loads((sessions / f"{task}-{lang}-{n}.json").read_text())
                if (record["task"], record["language"], record["replica"]) != (task, lang, n):
                    raise ValueError("solver identity mismatch")
                if seen.intersection(record["ids"]) or len(set(record["ids"])) != len(record["ids"]):
                    raise ValueError("reused provider response")
                seen.update(record["ids"])
                if [row["stage"] for row in record["observations"]] != list(range(1, 6)):
                    raise ValueError("stage missing")
                totals[lang]["tokens"] += record["tokens"]
                for row in record["observations"]:
                    totals[lang]["errors"] += len(row["wrong"])
                    totals[lang]["cases"] += len(HIDDEN_SEEDS)
                observations.extend(record["observations"])
    b = totals["b"]
    passed = all(b["errors"] <= v["errors"] and b["tokens"] < v["tokens"] for k, v in totals.items() if k != "b")
    return {"passed": passed, "model": MODEL, "totals": totals, "observations": observations}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("availability", "preflight", "solve", "score", "aggregate", "lock"))
    parser.add_argument("--task", choices=TASKS)
    parser.add_argument("--language", choices=ENTRY)
    parser.add_argument("--replica", type=int, choices=range(1, 4))
    parser.add_argument("--image")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.action == "availability":
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print("Haiku provider credential absent")
            return
        if request("models/" + MODEL)["id"] != MODEL:
            raise SystemExit("Pinned model unavailable")
        print("Haiku provider credential present; model metadata verified")
    elif args.action == "lock":
        entries = {}
        for path in sorted(HERE.iterdir()):
            if path.name in ("trial.py", "cases.py", "changes.json", "PROTOCOL.md", "image.sh", "gate.py",
                             "intake.py", "resolve.cjs", "provider.go.tmpl"):
                entries[path.name] = digest(path.read_bytes())
        for name in (".github/workflows/maintenance-haiku.yml", "experiments/sibling/checks.py"):
            entries[name] = digest((REPO / name).read_bytes())
        for path in sorted((HERE / "providers-v2").rglob("*")):
            if path.is_file():
                entries[str(path.relative_to(HERE))] = digest(path.read_bytes())
        for task, make in TASKS.items():
            for stage in range(1, 6):
                cases = [(inbound(task, feed, stage), expected) for feed, expected in
                         (make(stage, seed) for seed in HIDDEN_SEEDS)]
                entries[f"{task}-stage-{stage}"] = digest(json.dumps(cases, sort_keys=True, separators=(",", ":")).encode())
        print(json.dumps({"archive": ARCHIVE, "model": MODEL, "sha256": entries}, indent=2))
    elif args.action == "preflight":
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            starter(args.task, args.language, root)
            if args.language == "b":
                intake_preflight(root, args.image, args.task)
            ok, feedback = public_check(root, args.image, args.task, args.language, 0)
            print(feedback)
            if not ok:
                raise SystemExit(1)
    elif args.action == "solve":
        solve(args.task, args.language, args.replica, args.out, args.image)
    elif args.action == "score":
        evidence = score_one(args.out, args.image, args.task, args.language, args.replica)
        write_json(args.out / f"{args.task}-{args.language}-{args.replica}.json", evidence)
    else:
        write_json(args.out / "results.json", aggregate(args.out))


if __name__ == "__main__":
    main()
