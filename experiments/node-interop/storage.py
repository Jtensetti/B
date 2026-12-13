"""Measure four locally trusted deliveries of the same Go, Python and npm program."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import platform
import random
import statistics
import subprocess
import tempfile
import time
import zipfile


HERE = Path(__file__).resolve().parent
PROFILES = ("fast-start", "compact", "zstd", "zstd-small-window")
SEED = 20261213


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def cases():
    source = HERE.parents[1] / "tests/test_release_interop.py"
    tree = ast.parse(source.read_bytes())
    fn = next(x for x in tree.body if isinstance(x, ast.FunctionDef)
              and x.name == "test_resolve_release_from_encoded_catalog")
    data = next(x.value for x in fn.body if isinstance(x, ast.Assign)
                and isinstance(x.targets[0], ast.Name) and x.targets[0].id == "rows")
    raw = json.dumps(ast.literal_eval(data), sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(raw).hexdigest() != "af7fc045e8aee347b683d01710f0c778d14049b18dac5999e02e3d2db2fd0cdd":
        raise ValueError("the reference cases have changed")
    return raw


def launch(engine, path, sha, row, work):
    env = {"PATH": "", "HOME": work, "TMPDIR": work, "BPACK_CACHE": work / "cache"}
    start = time.monotonic_ns()
    run = subprocess.run([engine, "run", "--expect-sha256", sha, path], cwd=work, env=env,
                         input=row["stdin"].encode(), capture_output=True, timeout=60)
    duration = (time.monotonic_ns() - start) / 1e6
    if (run.returncode, run.stdout, run.stderr) != (0, row["stdout"].encode(), b""):
        raise ValueError(f"{path.name} failed a reference case")
    return duration


def measure(engine, root):
    rows = json.loads(cases())
    order = list(PROFILES)
    rng = random.Random(SEED)
    identity = None
    profiles = {}
    files = {name: root / (name + ".hive") for name in order}
    for name, path in files.items():
        sha = digest(path)
        with zipfile.ZipFile(path) as archive:
            spec = json.loads(archive.read("bpack.json"))
        # Seek offsets are storage data. Keep every program and launch property.
        spec.pop("deflate_restarts", None)
        if identity is None:
            identity = spec
        if spec != identity:
            raise ValueError("profile changes the runtime payload")
        profiles[name] = dict(sha256=sha, bytes=path.stat().st_size, cold_ms=[], warm_ms=[])
        with tempfile.TemporaryDirectory() as work:
            for row in rows:
                launch(engine, path, sha, row, Path(work))
    sequence = []
    for _ in range(5):
        rng.shuffle(order)
        sequence.append(list(order))
        for name in order:
            cell = profiles[name]
            with tempfile.TemporaryDirectory() as work:
                for mode in ("cold_ms", "warm_ms"):
                    cell[mode].append(launch(engine, files[name], cell["sha256"], rows[0], Path(work)))
    for cell in profiles.values():
        for key in ("cold_ms", "warm_ms"):
            cell["median_" + key] = statistics.median(cell[key])
    return dict(engine=digest(engine), platform=platform.platform(), python=platform.python_version(),
                files=len(identity["targets"][0]["files"]), seed=SEED, sequence=sequence,
                cases_sha256=hashlib.sha256(cases()).hexdigest(), cases_per_profile=len(rows), profiles=profiles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--write-cases", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.write_cases:
        with args.write_cases.open("xb") as target:
            target.write(cases())
        return
    if not (args.out and args.archives and args.engine) or args.out.exists():
        parser.error("choose --engine, --archives and an unused --out path")
    report = measure(args.engine.resolve(strict=True), args.archives.resolve(strict=True))
    with args.out.open("x", encoding="utf-8") as target:
        json.dump(report, target, indent=2)
        target.write("\n")


if __name__ == "__main__":
    main()
