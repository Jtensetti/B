"""Run trusted, previously registered scientific clients through the hosted CLI.

This is an output replay, independent of the Linux resource and transfer trials.
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ARCHIVE = json.loads((HERE / "corpus.json").read_bytes())["sources"][0]
LARGE = HERE.parent / "large-library-workloads"


def clients(directory):
    yield REPO / "examples/numpy_unchecked.bee", ["6"]
    existing = runpy.run_path(str(LARGE / "run.py"))
    existing["write_csv"](directory / "ledger.csv")
    for name, _, _, answer in existing["CASES"]:
        yield LARGE / (name + ".bee"), list(map(str, answer))
    for series in range(2, 6):
        root = HERE.parent / f"bpack-series{series}"
        # The second series stores outputs in the runner, the later ones in JSON.
        answers = ({"numpy": "23421899505664", "scipy": "167424176327", "pandas": "4999050045"}
                   if series == 2 else json.loads((root / "answers.json").read_bytes()))
        for name in ("numpy", "scipy", "pandas"):
            yield root / "fixtures" / (name + ".bee"), [
                "ready" if series == 2 else name + "-ready", answers[name]]


def run(directory):
    env = dict(PATH="", HOME=str(directory), TMPDIR=str(directory), PYTHONPATH=str(REPO),
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    rows = []
    for path, expected in clients(directory):
        relative = path.relative_to(REPO).as_posix()
        digest = sha256(path.read_bytes()).hexdigest()
        if ARCHIVE["files"][relative] != digest:
            raise ValueError(f"source differs from the original {relative}")
        p = subprocess.run([sys.executable, "-m", "b_lang.cli", "run", path],
                           env=env, cwd=directory, input=b"go\n", capture_output=True, timeout=120)
        output = p.stdout.decode().splitlines()
        ok = p.returncode == 0 and output == expected
        rows.append(dict(source=relative, sha256=digest, expected=expected, stdout=output,
                         exit=p.returncode, stderr=p.stderr.decode(errors="replace").replace(str(REPO), ".")
                         .replace(str(directory), "<tmp>").replace(sys.prefix, "<venv>")[-500:], ok=ok))
        print(relative, "passed" if ok else "failed", flush=True)
    return dict(archive=ARCHIVE["commit"], python=platform.python_version(), platform=platform.platform(),
                packages={name: version(name) for name in ("numpy", "scipy", "pandas", "lark")}, rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("choose a new report path")
    with tempfile.TemporaryDirectory() as work:
        result = run(Path(work))
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    raise SystemExit(0 if len(result["rows"]) == 16 and all(r["ok"] for r in result["rows"]) else 1)
