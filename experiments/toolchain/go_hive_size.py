"""Build the fixed Go probe Hive or compare two trusted archives on one host."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
EDITION = "0.39-preview"
SOURCE = "2ea9c51992158cb2852bced21b3632809b81b2f33b7a6084383b58ffa81a18bf"
EXPECTED = "7a5690248ed1471114a675334acd092a49464711def6bbb0e165fc8215429db5"
VALUE = "Öresund"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "duplicate JSON key")
    return result


def answers(data):
    # The canonical representation distinguishes true, 1, 1.0, 0.0 and -0.0.
    return [json.dumps(json.loads(line, object_pairs_hook=unique), sort_keys=True, allow_nan=False)
            for line in data.decode("utf-8").splitlines()]


def fixtures():
    folder = HERE / "go_results"
    programs, expected = [], bytearray()
    for name in ("text", "numeric", "system"):
        programs.extend((folder / f"{name}.bee").read_text(encoding="utf-8").splitlines())
        expected.extend((folder / f"{name}.expected").read_bytes().replace(b"\r\n", b"\n"))
    source = "".join(line + "\n" for imports in (True, False) for line in programs
                     if line.startswith("use ") == imports).encode()
    require(hashlib.sha256(source).hexdigest() == SOURCE, "changed combined Go source")
    require(hashlib.sha256(expected).hexdigest() == EXPECTED, "changed Go expectations")
    rows = answers(expected)
    require(len(rows) == 51, "expected 51 JSON lines")
    return source, rows


def inspect(path):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("bpack.json"), object_pairs_hook=unique)
    require(manifest["edition"] == EDITION and len(manifest["targets"]) == 1, "wrong target or edition")
    target = manifest["targets"][0]
    files = target["files"]
    require(not any(f["path"].endswith(".bee") for f in files), "unexpected source in archive")
    hosts = {f["path"]: f["size"] for f in files if f["path"].startswith("hosts/")}
    require("hosts/hosts.json" in hosts, "no bundled host manifest")
    return dict(sha256=digest(path), bytes=path.stat().st_size, os=target["os"], arch=target["arch"],
                host_bytes=sum(hosts.values()), hosts=hosts)


def build(root, archive, source, native):
    require((root / "b_lang/cli.py").is_file(), "expected a Bee checkout")
    env = dict(os.environ, PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1",
               GOPROXY="off", GOWORK="off", GOTOOLCHAIN="local")
    with tempfile.TemporaryDirectory(prefix="bee-go-source-") as directory:
        app = Path(directory) / "all.bee"
        require(not any((p / "b.toml").exists() for p in app.parents), "choose a clean temporary directory")
        app.write_bytes(source)
        staged = app.with_suffix(".hive")
        start = time.perf_counter_ns()
        process = subprocess.run([sys.executable, "-m", "b_lang.cli", "build", app, "--strict", "--edition",
                                  EDITION, "--target", "hive", "-o", staged, *(["--go-native"] if native else [])], cwd=root, env=env, input=b"",
                                 capture_output=True, timeout=900)
        seconds = (time.perf_counter_ns() - start) / 1e9
        require(not process.returncode, f"build failed: {process.stderr[-900:]!r}")
        inspect(staged)
        with staged.open("rb") as src, archive.open("xb") as dest:
            shutil.copyfileobj(src, dest)
    return dict(seconds=seconds, python=sys.version.split()[0],
                adapter_sha256=digest(root / "b_lang/goadapter.py"),
                packager_sha256=digest(root / "b_lang/bpack_host_build.py"))


def launch(engine, path, sha, home, expected, phase):
    cache = home / "cache"
    require(cache.exists() == (phase == "warm"), "unexpected initial cache state")
    env = dict(PATH="", HOME=str(home), BPACK_CACHE=str(cache), BEE_CHECK_GO_RESULTS=VALUE)
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(home), TMP=str(home), TEMP=str(home))
    start = time.perf_counter_ns()
    run = subprocess.run([engine, "run", "--expect-sha256", sha, path], cwd=home, env=env,
                         input=b"", capture_output=True, timeout=120)
    duration = (time.perf_counter_ns() - start) / 1e6
    require(not run.returncode and not run.stderr, f"replay failed: {run.returncode} {run.stderr[-500:]!r}")
    actual = answers(run.stdout)
    require(len(actual) == len(expected), f"received {len(actual)} answers, expected {len(expected)}")
    for pos, (got, want) in enumerate(zip(actual, expected), 1):
        require(got == want, f"wrong JSON at line {pos}: {got[:200]} vs {want[:200]}")
    require(cache.is_dir() and any(cache.iterdir()), "no Hive cache after launch")
    return duration


def compare(engine, paths, metadata, expected, pairs):
    engine_sha = digest(engine)
    phases = ("cold", "warm")
    samples = []
    with tempfile.TemporaryDirectory(prefix="bee-go-replay-") as directory:
        root = Path(directory).resolve()
        copies = {}
        for i, (name, original) in enumerate(paths.items()):
            copies[name] = root / f"{i}.hive"
            shutil.copyfile(original, copies[name])
            require(digest(copies[name]) == metadata[name]["sha256"], "archive changed during relocation")
        for i in range(pairs):
            order = list(paths) if i % 2 == 0 else list(reversed(paths))
            sample = dict(order=order)
            # Every pair has two fresh homes, each reused once for the warm launch.
            with tempfile.TemporaryDirectory(dir=root) as work:
                homes = {name: Path(work) / name for name in paths}
                for home in homes.values():
                    home.mkdir()
                for phase in phases:
                    sample[phase] = {name: launch(engine, copies[name], metadata[name]["sha256"],
                                                 homes[name], expected, phase) for name in order}
            samples.append(sample)
        for name, copy in copies.items():
            require(digest(copy) == digest(paths[name]) == metadata[name]["sha256"], "archive changed")
    require(digest(engine) == engine_sha, "engine changed")
    medians = {p: {k: median(r[p][k] for r in samples) for k in paths} for p in phases}
    return dict(engine_sha256=engine_sha, pairs=pairs, launches=4 * pairs, outputs_per_launch=len(expected),
                BEE_CHECK_GO_RESULTS=VALUE, PATH="",
                method="Each cold run starts with an empty Hive cache. Warm reuses it once. "
                       "OS caches are uncontrolled. Elapsed time includes process startup and digest checks.",
                samples_ms=samples, median_ms=medians)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "compare"))
    parser.add_argument("--archive", required=True, type=Path, help="new Hive for build, existing Hive for compare")
    parser.add_argument("--root", type=Path, help="Bee checkout to build from (defaults to this repository)")
    parser.add_argument("--baseline", type=Path, help="existing trusted archive for comparison")
    parser.add_argument("--engine", type=Path, help="BVM for both archives")
    parser.add_argument("--pairs", type=int, default=2, help="even cold/warm pairs per archive, alternating order")
    parser.add_argument("--out", type=Path, help="new JSON report (defaults to stdout)")
    parser.add_argument("--go-native", action="store_true", help="build with the Preview Go runner")
    args = parser.parse_args()
    require(not args.go_native or args.command == "build", "--go-native requires build")
    require(args.pairs > 0 and args.pairs % 2 == 0, "use a positive even pair count")
    require(bool(args.baseline) == bool(args.engine), "comparison requires --baseline and --engine")
    if args.command == "compare":
        require(args.baseline and not args.root, "compare needs --baseline, --root applies only to build")
    if args.out:
        require(not os.path.lexists(args.out) and args.out.resolve() != args.archive.resolve(), "use a new report path")
    source, expected = fixtures()
    report = dict(edition=EDITION, source_sha256=SOURCE, expected_sha256=EXPECTED)
    if args.command == "build":
        require(not os.path.lexists(args.archive), "use a new archive path")
        report["build"] = build((args.root or HERE.parents[1]).resolve(), args.archive, source, args.go_native)
    current = inspect(args.archive)
    report["archive"] = current
    if args.baseline:
        require(not args.archive.samefile(args.baseline), "use two separate archives")
        before = inspect(args.baseline)
        require(all(current[k] == before[k] for k in ("os", "arch")), "different platform targets")
        report["baseline"] = before
        report["bytes_saved"] = {k: before[k] - current[k] for k in ("bytes", "host_bytes")}
        report["replay"] = compare(args.engine.resolve(strict=True),
                                  dict(baseline=args.baseline, archive=args.archive),
                                  dict(baseline=before, archive=current), expected, args.pairs)
    data = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            output.write(data + "\n")
        print(json.dumps(dict(bytes=current["bytes"], host_bytes=current["host_bytes"],
                              median_ms=report.get("replay", {}).get("median_ms"))))
    else:
        print(data)


if __name__ == "__main__":
    main()
