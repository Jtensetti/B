"""Run ordinary Go and Rust tests with the same frozen inputs on their respective native providers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from replay import HERE, SIBLING, SEEDS, apply_seed, workspace, cli


def command(args, folder):
    return subprocess.run(args, cwd=folder, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env={**os.environ, "CARGO_NET_OFFLINE": "true", "GOWORK": "off"}, timeout=150)


def literal(value, language):
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, bool):
        return str(value).lower()
    return repr(value)


def tests(project, language, package, rows, task):
    code = []
    for path, spec in rows.items():
        if not path.startswith(f"{language}:./libs/{package}."):
            continue
        member = path.rsplit(".", 1)[1]
        for i, case in enumerate(spec["calls"]):
            args = ", ".join(literal(v, language) for v in case["args"])
            expected = literal(case["output"], language)
            # Zone and Parse are (value, error) in Go. Their successful B call returns the value.
            if language == "go":
                result = f"v, err := lib.{member}({args}); if err != nil {{t.Fatal(err)}}" if member in ("Zone", "Parse") else f"v := lib.{member}({args})"
                code.append(f'func Test{member}{i}(t *testing.T) {{{result}; if v != {expected} {{t.Errorf("{member}: got %v", v)}}}}')
            else:
                code.append(f'#[test] fn test_{member}_{i}() {{assert_eq!(lib::{member}({args}), {expected}, "{member}");}}')
    if not code:
        raise RuntimeError(f"No {language} operations on {task}/{package}")
    native = project / (language + "-consumer")
    native.mkdir()
    dep = project / "libs" / package
    if language == "go":
        (native / "go.mod").write_text(f'module probe\n\ngo 1.22\nrequire example.com/{package} v0.0.0\nreplace example.com/{package} => ../libs/{package}\n')
        (native / "check_test.go").write_text(f'package probe\nimport ("testing"; lib "example.com/{package}")\n' + "\n".join(code))
        return native, ["go", "test", "-count=1", "."]
    (native / "src").mkdir()
    (native / "Cargo.toml").write_text(f'[package]\nname="probe"\nversion="0.1.0"\nedition="2021"\n[dependencies]\nlib={{package="{package}",path="../libs/{package}"}}\n')
    (native / "src/lib.rs").write_text("\n".join(code))
    return native, ["cargo", "test", "--offline", "--quiet"]


def main():
    out = Path(sys.argv[1])
    rows = []
    for task in ("task-a", "task-b"):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "ws"
            workspace(SIBLING/task, "b1", (SIBLING/"environment/node_modules").resolve(), project)
            config = HERE / ("delivery.json" if task=="task-a" else "payroll.json")
            q = cli(project, "qualify", "main.bee", "--cases", config)
            if q.returncode: raise RuntimeError(q.stderr)
            fixed = json.loads((project/"main.bee.api-lock.json").read_text())["operations"]
            for language, package in (("go", "tariff" if task=="task-a" else "hours"), ("rust", "geo" if task=="task-a" else "quarter")):
                dest, cmd = tests(project, language, package, fixed, task)
                base = command(cmd, dest)
                if base.returncode: raise RuntimeError(base.stdout)
                for seed in SEEDS[task]:
                    if not seed["file"].startswith(package+"/"): continue
                    file = project/"libs"/seed["file"]
                    clean = file.read_bytes()
                    try:
                        apply_seed(project, seed)
                        trial = command(cmd, dest)
                        attributed = seed["symbol"].lower() in trial.stdout.lower()
                        rows.append({"task": task, "language": language, "fault": seed["kind"], "symbol": seed["symbol"],
                                     "caught": bool(trial.returncode and attributed), "clean": True})
                    finally:
                        file.write_bytes(clean)
                        # Cargo tracks modification times. Force a fresh provider build between candidates.
                        if language == "rust": shutil.rmtree(dest/"target", ignore_errors=True)
    out.write_text(json.dumps(rows, indent=2)+"\n")
    print(rows)
    return int(not all(row["caught"] for row in rows))


if __name__=="__main__":
    raise SystemExit(main())
