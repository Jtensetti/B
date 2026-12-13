"""Reproduce the checksum-instrumented, single-CPU process comparison on Linux."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
REFS = ROOT / "build" / "refs"
PIN = "8d94524792ac2f5fd6cc6eed0a78160c7e2de815"
FILES = (
    "sample.txt", "expected.txt", "go/main.go", "javascript/main.js",
    "python/main.py", "rust/Cargo.toml", "rust/Cargo.lock",
    "rust/src/levenshtein_distance.rs", "rust/src/main.rs",
)
# SHA-256 of the instrumented sources in the first Bee comparison.
LOCK = {
    "go/main.go": "0c3e274caaeb325e3ada498601afa7268fb6f1e1d3dcb0ad8246b2170ac746a7",
    "javascript/main.js": "459f9e96367c9557f7c5185e9bb7e87db584f9b23d1bfb02fdcb8ddba6cbfa78",
    "python/main.py": "c74127ec0dabedbfa2b47681a12556e590bfabdd8eca9758d3ce33fb0795572b",
    "rust/src/main.rs": "79f5a10582ea415ee9ef076711c6e6ba14483da56963ad480f7265d6a9d150a4",
}
BEE = {
    "bench-10000.bee": "779f955b38678cc767ac489d2b686cc577da0ab82fc62e3352e150c226bc6cb9",
    "check.bee": "9ca584c15141c4fa4613b24ba04929ae396588fc05056619b256ab839fb5d54f",
}
SEED = 20261213
PASSES = 10_000


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(directory, hashes):
    for name, digest in hashes.items():
        if sha(directory / name) != digest:
            raise ValueError(f"source or binary changed: {name}")


def prepare(upstream):
    REFS.mkdir(parents=True)
    for name in FILES:
        path = REFS / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(subprocess.check_output(["git", "-C", upstream, "show", f"{PIN}:{name}"]))
    subprocess.run(["patch", "--batch", "--fuzz=0", "-p1"], cwd=REFS,
                   input=(ROOT / "checksum.patch").read_bytes(), check=True)
    verify(REFS, LOCK)
    subprocess.run(["go", "build", "-o", "bench", "main.go"], check=True,
                   cwd=REFS / "go", env=dict(os.environ, GO111MODULE="off", GOTOOLCHAIN="local"))
    subprocess.run(["cargo", "build", "--release", "--offline"], check=True, cwd=REFS / "rust",
                   env=dict(os.environ, CARGO_TARGET_DIR=str(REFS / "rust/target")))
    manifest = {
        "upstream": PIN,
        "hashes": {n: sha(REFS / n) for n in (*FILES, "go/bench", "rust/target/release/rust")},
        "versions": [subprocess.check_output(cmd, text=True).strip() for cmd in
                     (["go", "version"], ["rustc", "-V"], ["cargo", "-V"])],
    }
    (REFS / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def build_bee(directory, bvm, target):
    verify(ROOT, BEE)
    hashes = {"bvm": sha(bvm), **BEE}
    for source in BEE:
        output = directory / Path(source).stem
        subprocess.run([bvm, "build", ROOT / source, "--edition", "0.39-preview",
                        "--target", target, "-o", output], check=True)
        hashes[output.name] = sha(output)
    return hashes


def execute(language, directory, data, expected, vector=False):
    commands = {
        "rust": ["./target/release/rust"],
        "go": ["./bench"],
        "javascript": ["node", "main.js"],
        "python": [sys.executable, "main.py"],
        "bee": ["./check" if vector else "./bench-10000"],
    }
    bee = language == "bee"
    passes = 1 if vector else PASSES
    env = dict(os.environ, LC_ALL="C", GOMAXPROCS="1", ITERATIONS=str(passes),
               VERIFY_OUTPUT="1" if vector else "0")
    cwd = directory if bee else REFS / language
    start = time.perf_counter_ns()
    run = subprocess.run(commands[language], cwd=cwd, env=env, input=data if bee else None,
                         capture_output=True, check=True, timeout=3600)
    wall_ns = time.perf_counter_ns() - start
    if bee:
        result = json.loads(run.stdout)
        if run.stderr or (vector and (result != expected or any(type(x) is not int for x in result))):
            raise ValueError(f"unexpected Bee output: {run!r}")
        if vector:
            return
        if type(result) is not int or result != 2952 * passes:
            raise ValueError(f"wrong Bee checksum: {result}")
    else:
        lines = [f"checksum={2952 * passes}"]
        if vector:
            lines.append(",".join(map(str, expected)))
        if run.stderr.decode().splitlines() != lines:
            raise ValueError(f"wrong {language} checksum or vector: {run!r}")
        if vector:
            return
    return {"language": language, "wall_s": wall_ns / 1e9,
            "stdout": run.stdout.decode().strip(), "stderr": run.stderr.decode().strip()}


def measure(args):
    manifest = json.loads((REFS / "manifest.json").read_text())
    verify(REFS, manifest["hashes"])
    verify(REFS, LOCK)
    data = (REFS / "sample.txt").read_bytes()
    expected = [int(x) for x in (REFS / "expected.txt").read_text().split(",")]
    words = data.split(b"\n")
    if len(expected) != 1111 or sum(expected) != 2950 or words[0] != b"aa" or words[-1] != b"":
        raise ValueError("unexpected workload")
    folder = args.output.resolve() if args.output else ROOT / "build" / f"{args.mode}-{time.time_ns()}"
    folder.mkdir(parents=True)
    print(f"Output: {folder}", flush=True)
    python_only = args.mode == "python"
    languages = ["python"] if python_only else ["bee", "rust", "go", "javascript"]
    if not python_only:
        manifest["bee"] = build_bee(folder, args.bvm.resolve(), args.target)
        manifest["target"] = args.target
        manifest["node"] = subprocess.check_output(["node", "--version"], text=True).strip()
    cpu = min(os.sched_getaffinity(0)) if args.cpu is None else args.cpu
    os.sched_setaffinity(0, {cpu})
    rng = random.Random(SEED)
    schedule = [] if args.mode == "check" else [languages]
    if args.mode == "compare":
        schedule += [rng.sample(languages, len(languages)) for _ in range(5)]
    manifest.update(
        cpu=cpu, platform=platform.platform(), python=sys.version, mode=args.mode,
        cpu_model=next((x.split(":", 1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                        if x.startswith("model name")), platform.machine()),
        seed=SEED, schedule=schedule, passes=PASSES, warmup_blocks=int(args.mode == "compare"),
        runner=sha(Path(__file__)), started_unix=time.time(), gomaxprocs=1,
    )
    (folder / "protocol.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for lang in languages:
        execute(lang, folder, data, expected, vector=True)
        print(f"{lang}: all {len(expected)} distances match", flush=True)
    samples = {lang: [] for lang in languages}
    with (folder / "runs.jsonl").open("x") as log:
        for index, block in enumerate(schedule):
            warmup = index < manifest["warmup_blocks"]
            for lang in block:
                row = execute(lang, folder, data, expected)
                row.update(block=index, warmup=warmup, checksum=2952 * PASSES)
                print(json.dumps(row), file=log, flush=True)
                print(json.dumps(row), flush=True)
                if not warmup:
                    samples[lang].append(row["wall_s"])
    summary = {k: {"median_s": statistics.median(v), "samples_s": v}
               for k, v in samples.items() if v}
    result = {"vector_length": len(expected), "verified": languages, "timings": summary}
    (folder / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("prepare").add_argument("upstream", type=Path)
    for name in ("check", "compare", "python"):
        sub = modes.add_parser(name)
        sub.add_argument("--cpu", type=int)
        sub.add_argument("--output", type=Path)
        if name != "python":
            sub.add_argument("--bvm", type=Path, required=True)
            sub.add_argument("--target", default="native")
    args = parser.parse_args()
    if args.mode == "prepare":
        prepare(args.upstream)
    else:
        measure(args)


if __name__ == "__main__":
    main()
