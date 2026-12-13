"""Reclassify the pinned Preview rejections without starting any built programs."""
import argparse
import ast
from collections import Counter
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
COVERAGE = runpy.run_path(str(HERE / "coverage.py"))
digest = COVERAGE["digest"]
TASKS = "experiments/first-try-100/tasks.py"
TASK_SHA = "8362406c45c7a43933676f203ec290da00a8b3f975daa5809221b474574a639d"
MODULES = {
    "design/pollen/theme.bee": "design/pollen/gallery.bee",
    "examples/web/nordic_cloud_studio/theme.bee": "examples/web/nordic_cloud_studio/app.bee",
    "examples/web/nordic_cloud_studio/model.bee": "examples/web/nordic_cloud_studio/app.bee",
}
FRAGMENTS = {"examples/also/sunday.bee", "examples/ask/sunday.bee"}
FIXTURES = {
    "tests/native_fixtures/editions/record-missing-option-038.bee": "0.38",
    "tests/native_fixtures/scale.bee": "0.20.1",
    "tests/native_fixtures/program.bee": "0.33",
    "tests/native_fixtures/editions/client.bee": "0.20.1",
}
FOREIGN = re.compile(r"(?m)^\s*(?:use|adopt)\s+([^\s:]+)")


def require(condition, why):
    if not condition:
        raise ValueError(why)


def pinned_auxiliary(commit):
    def read(name):
        return subprocess.check_output(["git", "-C", REPO, "show", f"{commit}:{name}"])

    # Read only fixed, literal Bee provider sources. Never import or execute a study harness.
    tasks = read(TASKS)
    require(digest(tasks) == TASK_SHA, "unexpected task definitions")
    providers = {}
    for call in ast.walk(ast.parse(tasks)):
        if not isinstance(call, ast.Call):
            continue
        for kw in call.keywords:
            if kw.arg == "upstream_lib_src":
                name, text = ast.literal_eval(call.args[0]), ast.literal_eval(kw.value)
                require(name not in providers and not FOREIGN.search(text), "unexpected provider")
                providers[name] = text
    require(set(providers) == {"D05", "D21", "D22", "D23", "D24", "D25"}, "provider set changed")
    editions = json.loads(read("b_lang/nativevm/source-editions.json"))["editions"]
    return providers, [e for e in editions if e != "0.39-preview"]


def hosted_worker(mode, name, output):
    """Called in a fresh isolated interpreter. Load only the current trusted compiler."""
    def audit(event, args):
        if (event.startswith(("subprocess.", "socket.", "os.exec", "os.spawn", "os.posix_spawn"))
                or event == "os.system" or (event == "exec" and args[0].co_filename == "<B>")):
            raise RuntimeError(f"unexpected operation {event}")
        if event == "open" and str(args[0]).endswith(".xz") and Path(str(args[0])).parent.name == "editions":
            raise RuntimeError("an archived reader was requested")

    sys.addaudithook(audit)
    sys.path.insert(0, str(REPO))
    from b_lang.cli import compile_file, main
    from b_lang.types import BError
    path = Path(name)
    require(not FOREIGN.search(path.read_text(encoding="utf-8")), "host-dependent source")
    if mode == "web-live":
        # Explicit project editions normally run archived Python. Probe only the live backend here.
        from b_lang.lowering_web import WebLowerer
        try:
            checked = compile_file(path)
            if checked.diagnostics:
                raise BError("E_STRICT", "live backend diagnostics")
            Path(output).write_bytes(WebLowerer().lower_web(checked.optimized_ir).encode())
        except BError as exc:
            print(f"{exc.code}: {exc.message}", file=sys.stderr)
            return 1
        return 0
    if mode == "delta":
        require(not FOREIGN.search(path.with_name("booking.bee").read_text(encoding="utf-8")),
                "host-dependent companion")
        return main(["build", str(path.with_name("booking.bee")), "--with", name,
                     "--target", "py", "-o", output])
    require(mode == "web", "unexpected hosted mode")
    return main(["build", name, "--strict", "--target", "web", "-o", output])


class Builder:
    def __init__(self, engine, root, work):
        self.engine = engine
        self.root = root
        self.work = work
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        self.env.update(PATH="", NO_EMOJI="1", HOME=str(work), USERPROFILE=str(work),
                        TMPDIR=str(work), TEMP=str(work), TMP=str(work), BPACK_CACHE=str(work / "cache"))

    def invoke(self, *args):
        return subprocess.run(args, cwd=self.root, env=self.env, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=30)

    def build(self, name, mode, edition=None, flags=()):
        output = self.work / {"web": "page.html", "web-live": "live.html", "delta": "revision.py",
                              "provider": "upstream.comb"}.get(mode, "result.comb")
        output.unlink(missing_ok=True)
        if edition:
            command = (self.engine, "build", name, "--target", "comb", "--edition", edition,
                       *flags, "-o", output)
        else:
            command = (sys.executable, "-I", "-B", Path(__file__).resolve(), "--worker", mode, name, output)
        try:
            proc = self.invoke(*command)
            if proc.returncode:
                error = re.search(rb"\b(E_[A-Z0-9_]+):", proc.stderr)
                if (proc.returncode == 1 and error and not proc.stdout and not output.exists()
                        and b"Traceback (most recent call last)" not in proc.stderr
                        and error[1] not in {b"E_IO", b"E_USAGE", b"E_BIR", b"E_INTERNAL"}):
                    rejected = {"status": "rejected", "reason": error[1].decode()}
                    rename = re.search(rb"E_NAME: (\w+) was renamed to (\w+) in B 0.38", proc.stderr)
                    if rename:
                        rejected["first_rename"] = [s.decode() for s in rename.groups()]
                    return rejected
                return {"status": "error", "reason": "process failure", "exit": proc.returncode}
            if proc.stderr or proc.stdout or not output.is_file():
                return {"status": "error", "reason": "unexpected build response"}
            raw = output.read_bytes()
            if edition:
                doc = json.loads(raw)
                check = self.invoke(self.engine, "check", output)
                valid = (doc.get("schema") == "bir" and doc.get("language_edition") == edition and
                         not check.returncode and not check.stdout and not check.stderr)
            elif mode == "delta":
                ast.parse(raw)
                valid = bool(raw)
            else:
                valid = (raw.startswith(b"<!doctype html>") and b"<script>" in raw
                         and raw.rstrip().endswith(b"</html>"))
            if not valid:
                return {"status": "error", "reason": "invalid product"}
            return {"status": "built", "bytes": len(raw), "sha256": digest(raw)}
        except subprocess.TimeoutExpired:
            return {"status": "error", "reason": "timeout"}
        except (ValueError, SyntaxError, OSError) as exc:
            return {"status": "error", "reason": type(exc).__name__}

    def archive(self, name, edition, target):
        output = self.work / ("package." + target)
        try:
            built = self.invoke(self.engine, "build", name, "--edition", edition,
                                "--target", target, "-o", output)
            if built.returncode or built.stderr or built.stdout or not output.is_file():
                return {"status": "error", "reason": "archive build failed"}
            raw = output.read_bytes()
            check = self.invoke(self.engine, "verify", "--expect-sha256", digest(raw), output)
            if check.returncode or check.stderr or not check.stdout.startswith(b"Verified "):
                return {"status": "error", "reason": "archive verification failed"}
            return {"status": "built", "target": target, "bytes": len(raw), "sha256": digest(raw)}
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"status": "error", "reason": type(exc).__name__}


def classify(builder, name, providers, editions):
    text = (builder.root / name).read_text(encoding="utf-8")
    hosts = sorted(set(FOREIGN.findall(text)))
    if hosts:
        return dict(route="foreign", status="unprobed", hosts=hosts)
    if name.startswith(("experiments/sqlite-hive/", "experiments/bee-rust-replacement/native/")):
        kind = "consumer-example" if name.endswith("examples.bee") else "native-provider"
        return dict(route=kind, status="unprobed")
    if name in MODULES:
        return dict(route="web-module", status="component", entry=MODULES[name])
    if name in FRAGMENTS:
        return dict(route="delta", companion="booking.bee", **builder.build(name, "delta"))
    if re.search(r"(?m)^\s*(?:state|style|view)\b", text):
        route = "web-live" if name == "design/pollen/gallery.bee" else "web"
        imports = re.findall(r'(?m)^import\s+"([^"]+)"', text)
        dependencies = {str((Path(name).parent / path).with_suffix(".bee").as_posix()) for path in imports}
        require(dependencies == {k for k, v in MODULES.items() if v == name}, f"unexpected imports in {name}")
        require(all(not FOREIGN.search((builder.root / p).read_text(encoding="utf-8")) for p in dependencies),
                "unexpected host dependency")
        return dict(route=route, **builder.build(name, route))

    task = Path(name).parent.name
    if name.startswith("experiments/first-try-100/") and task in providers:
        upstream = builder.work / "upstream.bee"
        upstream.write_bytes(providers[task].encode())
        provider = builder.build(upstream, "provider", "0.37")
        if provider["status"] != "built":
            return dict(route="adapter", provider=provider, status="error", reason="provider unavailable")
        flags = ("--library", f"upstream={builder.work / 'upstream.comb'}")
        result = builder.build(name, "adapter", "0.37", flags)
        return dict(route="adapter", edition="0.37", provider=provider, **result)

    if name in FIXTURES:
        route, primary = "fixture", FIXTURES[name]
    elif name == "engine/page.bee":
        route, primary = "queens", "0.38"
    elif name.startswith("experiments/first-try-100/"):
        route, primary = "standalone", "0.37"
    elif name.startswith("experiments/bpack-series") and name.endswith("/pure.bee"):
        route, primary = "pure-bpack-source", "0.37"
    else:
        route, primary = "unknown", None
    # Go's current parser exposes static feature profiles. No historical program or reader is run.
    trials = {e: builder.build(name, "native", e) for e in editions}
    accepted = [e for e, result in trials.items() if result["status"] == "built"]
    status = trials[primary]["status"] if primary else "unknown"
    if any(t["status"] == "error" for t in trials.values()):
        status = "error"
    row = dict(route=route, edition=primary, status=status, accepted=accepted, trials=trials)
    if route in ("pure-bpack-source", "queens"):
        row["archive"] = builder.archive(name, primary, "bpack" if route == "pure-bpack-source" else "hive")
        if row["archive"]["status"] != "built":
            row["status"] = "error"
    if name == "tests/native_fixtures/editions/client.bee":
        # docs/compatibility.md supplies the binding. Do not execute consumer examples.
        provider = str(Path(name).with_name("library.bee"))
        row["provider"] = builder.build(provider, "provider", "0.33")
        flags = ("--library", f"rates={builder.work / 'upstream.comb'}", "--bind", "price=rates.tariff")
        row["linked"] = builder.build(name, "linked", primary, flags)
        if row["provider"]["status"] != "built" or row["linked"]["status"] != "built":
            row["status"] = "error"
    if name.endswith("record-missing-option-038.bee"):
        row["expected_preview_rejection"] = "E_ARITY"
    if name == "tests/native_fixtures/scale.bee":
        row["expected_0.33_rejection"] = "E_UNIT"
    return row


def hosted_identity():
    compiler = REPO / "b_lang"
    paths = [p for p in compiler.iterdir() if p.suffix in (".py", ".lark", ".json", ".xz")]
    files = {p.name: digest(p.read_bytes()) for p in paths}
    return digest(json.dumps(files, sort_keys=True).encode())


def collect(engine, queens, checkpoint):
    from importlib.metadata import version
    before = hosted_identity()
    engine_hash = digest(engine.read_bytes())
    python, lark = sys.version.split()[0], version("lark")
    raw = (HERE / "corpus.json").read_bytes().replace(b"\r\n", b"\n")
    require(digest(raw) == COVERAGE["PLAN_SHA256"], "unexpected corpus")
    plan = json.loads(raw)
    snapshot = checkpoint.read_bytes()
    baseline = json.loads(snapshot, object_pairs_hook=COVERAGE["unique_keys"])
    require(baseline["corpus_sha256"] == digest(raw) and baseline["scope"] == "full", "wrong checkpoint")
    pairs = baseline["outcomes"]
    keys = {s["repository"] + "/" + p for s in plan["sources"] for p in s["files"] if p.endswith(".bee")}
    require(keys == set(pairs) and len(keys) == 432, "incomplete checkpoint")
    providers, editions = pinned_auxiliary(plan["sources"][0]["commit"])
    rows = []
    with tempfile.TemporaryDirectory(prefix="bee-cross-workflows-") as work:
        base = Path(work)
        require(not any((p / "b.toml").exists() for p in base.parents), "choose a clean temporary directory")
        for i, repo in enumerate((REPO, queens)):
            origin, root = plan["sources"][i], base / str(i)
            COVERAGE["extract"](repo, origin, root)
            for name in origin["files"]:
                if not name.endswith(".bee"):
                    continue
                key = origin["repository"] + "/" + name
                if not all(code.startswith("E_") for code in pairs[key]):
                    continue
                with tempfile.TemporaryDirectory(dir=base) as temp:
                    outcome = classify(Builder(engine, root, Path(temp)), name, providers, editions)
                rows.append(dict(path=key, preview=pairs[key], **outcome))
    require(len(rows) == 329, "joint-rejection population has changed")
    require(before == hosted_identity(), "hosted compiler changed during measurement")
    require(engine_hash == digest(engine.read_bytes()), "engine changed during measurement")
    counts = Counter((r["route"], r["status"]) for r in rows)
    return dict(corpus_sha256=digest(raw), checkpoint_sha256=digest(snapshot),
                hosted_sha256=before, python=python, lark=lark,
                engine_sha256=engine_hash, task_definitions_sha256=TASK_SHA,
                total=len(keys), both_rejected=len(rows),
                statuses=dict(Counter(r["status"] for r in rows)),
                summary={f"{k}/{s}": n for (k, s), n in sorted(counts.items())}, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--queens", type=Path, default=REPO.parent / "queens-hive")
    parser.add_argument("--checkpoint", type=Path, default=HERE / "checkpoint.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "choose a new report path")
    report = collect(args.engine.resolve(strict=True), args.queens, args.checkpoint)
    COVERAGE["write_json"](args.out, report)
    print(json.dumps(report["summary"], sort_keys=True))
    return int(any(r["status"] == "error" for r in report["rows"]))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        raise SystemExit(hosted_worker(*sys.argv[2:]))
    raise SystemExit(main())
