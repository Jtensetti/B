"""Replay the pre-registered upstream edits on six archived clients before application startup."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIBLING = HERE.parent / "sibling"
sys.path.insert(0, str(SIBLING / "border"))
from run import SEEDS, apply_seed, workspace


def cli(cwd, *args):
    return subprocess.run([sys.executable, "-m", "b_lang.cli", *map(str, args)], cwd=cwd,
                          env={**os.environ, "PYTHONPYCACHEPREFIX": str(cwd / "pycache")},
                          text=True, capture_output=True, timeout=180)


def result(proc):
    return (proc.stderr or proc.stdout).strip()[-1200:]


def measure(task, solver, dependencies):
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "project"
        workspace(SIBLING / task, solver, dependencies, project)
        cases = HERE / ("delivery.json" if task == "task-a" else "payroll.json")
        calibration = cli(project, "qualify", "main.bee", "--cases", cases)
        if calibration.returncode:
            raise RuntimeError(f"{task}/{solver} qualification: {result(calibration)}")
        def check():
            return cli(project, "check", "main.bee", "--strict")
        controls, faults = {}, {}
        for seed in SEEDS[task]:
            path = project / "libs" / seed["file"]
            original = path.read_bytes()
            try:
                apply_seed(project, seed)
                trial = check()
                diagnostic = result(trial)
                kind = "behavior" if "E_API_BEHAVIOR" in diagnostic else "static"
                attributed = seed["symbol"].lower() in diagnostic.lower()
                relevant = kind == "behavior" or any(c in diagnostic for c in ("E_TYPE", "E_ARITY", "E_FOREIGN", "E_API_SIGNATURE"))
                faults[seed["kind"]] = {"detected": bool(trial.returncode and attributed and relevant),
                                        "method": kind, "diagnostic": diagnostic}
            finally:
                path.write_bytes(original)
                if path.suffix == ".py":
                    shutil.rmtree(project / "pycache", ignore_errors=True)
        originals = {seed["file"]: (project / "libs" / seed["file"]).read_bytes() for seed in SEEDS[task]}
        for control in ("clean", "comments", "equivalent"):
            for name, content in originals.items():
                (project / "libs" / name).write_bytes(content)
            for seed in SEEDS[task]:
                path = project / "libs" / seed["file"]
                source = path.read_text()
                if control == "comments":
                    marker = "#" if path.suffix == ".py" else "//"
                    path.write_text(source + "\n" + marker + " maintenance\n")
                if control == "equivalent" and seed["kind"] == "unit":
                    orig = seed["before"]
                    replacement = orig.replace("1.25", "(5.0 / 4.0)") if task == "task-a" else orig.replace("60.0", "(30.0 + 30.0)")
                    assert orig in source and replacement != orig
                    path.write_text(source.replace(orig, replacement))
            run = check()
            controls[control] = {"accepted": run.returncode == 0, "diagnostic": result(run) if run.returncode else ""}
        return {"task": task, "solver": solver, "controls": controls, "faults": faults}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modules", type=Path, default=SIBLING / "environment/node_modules")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--solver", choices=("b1", "b2", "b3"))
    parser.add_argument("--task", choices=("task-a", "task-b"))
    args = parser.parse_args()
    rows = []
    for task in ([args.task] if args.task else ["task-a", "task-b"]):
        for solver in ([args.solver] if args.solver else ["b1", "b2", "b3"]):
            row = measure(task, solver, args.modules.resolve())
            rows.append(row)
            print(task, solver, {k: v["detected"] for k, v in row["faults"].items()},
                  {k: v["accepted"] for k, v in row["controls"].items()}, flush=True)
            args.out.write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(all(f["detected"] for f in r["faults"].values())
                       and all(c["accepted"] for c in r["controls"].values()) for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
