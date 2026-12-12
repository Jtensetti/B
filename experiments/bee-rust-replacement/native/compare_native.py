"""One Linux series. The exit code reports verification success, including timing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile

from cases import case, edit, EDITS, PAIRS, DEADLINE_NS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARMS = ("bee", "rust")
LIBS = {"meter": "libstamp.so", "compression": "libz.so.1"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(*args, **kwargs):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True, **kwargs).stdout.strip()


def lock():
    files = {path: h for h, path in (line.split() for line in (HERE / "series1.sha256").read_text().splitlines())}
    if set(files) != {"stamp.c", "baseline.rs", "cases.py", *(name + ".bee" for name in EDITS)}:
        raise ValueError("incomplete workload lock")
    for path, want in files.items():
        if digest(HERE / path) != want:
            raise ValueError("changed workload: " + path)
    return files


def prepare(root):
    # Build the vendored engine via Go and the system C toolchain only.
    go = Path(shutil.which("go")).resolve()
    env = {"CGO_ENABLED": "1", "PATH": "/usr/bin:/bin", "HOME": str(Path.home()),
           "GOWORK": "off", "GOTOOLCHAIN": "local", "GOPROXY": "off"}
    command(go, "build", "-buildvcs=false", "-trimpath", "-tags=bee_native_cabi", "-mod=vendor",
            "-o", root / "bvm-native", ".", cwd=ROOT / "b_lang/nativevm", env=env)
    command("cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", HERE.parent / "meter.c", "-o", root / "meter")
    command("cc", "-O2", "-fPIC", "-shared", HERE / "stamp.c", "-o", root / LIBS["meter"])
    shutil.copyfile(ROOT / "LICENSE", root / "LICENSE")
    shutil.copyfile(Path("/lib") / (platform.machine() + "-linux-gnu") / LIBS["compression"], root / LIBS["compression"])
    (root / "libz.so").symlink_to(LIBS["compression"])
    shutil.copyfile("/usr/share/doc/zlib1g/copyright", root / "ZLIB")
    for alias, functions in {
        "meter": [("stamp", "stamp", "u64", 0), ("pid", "process_id", "u64", 0)],
        "compression": [("crc", "crc32_z", "u64_text", 2)],
    }.items():
        (root / (alias + ".json")).write_text(json.dumps({
            "library": LIBS[alias], "license": "LICENSE" if alias == "meter" else "ZLIB",
            "functions": [dict(name=n, symbol=s, type=t, arity=a) for n, s, t, a in functions]}))
    return {f: digest(root / f) for f in ("bvm-native", "meter", *LIBS.values())}


def verify_hive(app, providers):
    with zipfile.ZipFile(app) as z:
        target, = json.loads(z.read("bpack.json"))["targets"]
        files = {f["path"]: f["sha256"] for f in target["files"]}
        want = {"native-libraries/" + digest(path) + ".so" for path in providers.values()}
        licenses = {"licenses/" + alias + ".txt" for alias in providers}
        if (target["entry"] != "@bir" or target["args"] != ["app.comb"] or
                set(files) != want | {"app.comb"} | licenses):
            raise ValueError("unexpected payload in native Hive")
        for path, h in files.items():
            if hashlib.sha256(z.read("blobs/" + h)).hexdigest() != h or (path in want and h not in path):
                raise ValueError("wrong Hive member " + path)


def verify_answer(output, pid, expected):
    first, elapsed, provider_pid = output.splitlines()
    report = json.loads(first)
    if (report != expected or any(type(n) is not int for n in report) or
            int(provider_pid) != pid or int(elapsed) <= 0):
        raise ValueError(f"expected {expected} in {pid}, got {output!r}")
    return int(elapsed)


def run(root, app, data, expected, libs):
    with tempfile.TemporaryDirectory(dir=root) as raw:
        dest = Path(raw)
        binary = dest / "app"
        shutil.copy2(app, binary)
        for lib in libs:
            shutil.copyfile(lib, dest / lib.name)
        env = {"PATH": "", "HOME": raw, "BPACK_CACHE": str(dest / "cache")}
        with subprocess.Popen([root / "meter", "metrics", binary, "--first-answer"], cwd=dest,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=env, start_new_session=True) as proc:
            try:
                output, err = proc.communicate(data, timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                raise
        if proc.returncode or err:
            raise ValueError((proc.returncode, output, err))
        cold, rss, pid = map(int, (dest / "metrics").read_text().split())
        elapsed = verify_answer(output, pid, expected)
        if cold < elapsed or rss <= 0:
            raise ValueError("invalid meter output")
        return {"first_answer_ns": cold, "kernel_ns": elapsed, "peak_rss_kib": rss, "provider_pid": pid,
                "sha256": digest(binary), "bytes": binary.stat().st_size + sum(x.stat().st_size for x in libs)}


def trial(root, name, arm, data, expected):
    rust = arm == "rust"
    providers = {"meter": root / LIBS["meter"]}
    if name == "crc":
        providers["compression"] = root / LIBS["compression"]
    with tempfile.TemporaryDirectory(dir=root) as raw:
        build = Path(raw)
        src = build / ("baseline.rs" if rust else name + ".bee")
        original = (HERE / src.name).read_text()
        app = build / "app"
        if rust:
            args = ["rustc", "--edition", "2021", "--cfg", name, "-C", "opt-level=3",
                    "-C", "incremental=cache", "-L", f"native={root}", "-C", "link-arg=-Wl,-rpath,$ORIGIN",
                    src.name, "-o", "app"]
        else:
            args = [root / "bvm-native", "build-native-hive", src.name, "--edition", "0.39-preview",
                    "--self-contained", "-o", "app"]
            for alias in providers:
                args.extend(["--provider", f"{alias}={root}/{alias}.json"])
        result = {}
        for edited, label in enumerate(("clean", "edited")):
            src.write_text(edit(name, original, rust) if edited else original)
            start = time.monotonic_ns()
            command(*args, cwd=build, env=None if rust else {"PATH": "", "HOME": raw})
            result[label + "_build_ns"] = time.monotonic_ns() - start
            if not rust:
                verify_hive(app, providers)
            result[label] = run(root, app, data, expected[edited], providers.values() if rust else [])
        return result


def verdict(pairs):
    if len(pairs) != PAIRS:
        raise ValueError("incomplete trial series")
    return {
        label: {"late_pairs": [i for i, p in enumerate(pairs, 1)
                               if p["bee"][label]["first_answer_ns"] >= DEADLINE_NS],
                "slower_pairs": [i for i, p in enumerate(pairs, 1)
                                 if p["bee"][label]["kernel_ns"] > p["rust"][label]["kernel_ns"]]}
        for label in ("clean", "edited")
    }


def compare(cpu, report):
    report.update(workloads=lock(), commit=command("git", "rev-parse", "HEAD", cwd=ROOT),
                  cpu=cpu, system=platform.platform(), rust=command("rustc", "-Vv"), go=command("go", "version"),
                  cc=command("cc", "--version").splitlines()[0],
                  processor=next((s for s in Path("/proc/cpuinfo").read_text().splitlines()
                                  if s.startswith("model name")), platform.machine()))
    if command("git", "status", "--porcelain", "--untracked-files=no", cwd=ROOT):
        raise ValueError("tracked files differ from reported commit")
    runpy.run_path(str(HERE.parents[1] / "direct-zlib/run.py"))["deny_network"]()
    with tempfile.TemporaryDirectory(prefix="native-series-") as raw:
        root = Path(raw)
        report["tools"] = prepare(root)
        os.sched_setaffinity(0, {cpu})
        report["cases"] = {}
        for name in EDITS:
            data, original = case(name)
            edited_data, changed = case(name, True)
            if data != edited_data or original == changed:
                raise ValueError("edit must change only the answer")
            record = report["cases"][name] = {
                "input_sha256": hashlib.sha256(data).hexdigest(),
                "answers": [original, changed], "pairs": []}
            for i in range(PAIRS):
                order = ARMS[::-1] if i % 2 else ARMS
                pair = {"order": order}
                record["pairs"].append(pair)
                for arm in order:
                    pair[arm] = trial(root, name, arm, data, record["answers"])
            record["verdicts"] = verdict(record["pairs"])
    report["passed"] = all(not (v["late_pairs"] or v["slower_pairs"])
                           for c in report["cases"].values() for v in c["verdicts"].values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed": False}
    with args.output.open("x") as output:
        try:
            compare(args.cpu, result)
        except Exception as exc:
            result["error"] = repr(exc)
            raise
        finally:
            json.dump(result, output, indent=2)
            output.write("\n")
    raise SystemExit(0 if result["passed"] else 1)
