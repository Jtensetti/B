"""Replay the three preregistered hosted-library workloads on Linux."""
import argparse
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
N = 4_194_304
CSV_ROWS = 1_048_576
CASES = (
    ("numpy_dot", 5, 300, [4096 * sum(i * i for i in range(1024))]),
    ("scipy_filter", 7, 450, [N * (N - 1) // 2 + N - 1]),
    ("pandas_csv", 8, 450, [CSV_ROWS, CSV_ROWS * (CSV_ROWS - 1) // 2, -CSV_ROWS // 2]),
)


def package_version(package):
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def write_csv(path):
    with path.open("w", encoding="ascii", newline="\n") as out:
        out.write("row_id,amount\n")
        out.writelines(f"{i},{i % 64 - 32}\n" for i in range(CSV_ROWS))


def measure(command, directory, env, seconds, mib, expected):
    # wait4 returns the reaped child's own high-water mark, independent of
    # earlier measurements in this parent. Files avoid stdout/stderr pipe stalls.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        start = time.monotonic()
        with subprocess.Popen(command, cwd=directory, env=env, stdout=stdout, stderr=stderr) as child:
            timed_out = False
            while True:
                pid, status, usage = os.wait4(child.pid, os.WNOHANG)
                if pid:
                    break
                if time.monotonic() - start > seconds:
                    timed_out = True
                    child.kill()
                    _, status, usage = os.wait4(child.pid, 0)
                    break
                time.sleep(0.002)
            child.returncode = os.waitstatus_to_exitcode(status)
        elapsed = time.monotonic() - start
        stdout.seek(0)
        lines = stdout.read().decode("utf-8", errors="replace").splitlines()
        outcome = {
            "exit": child.returncode,
            "elapsed_seconds": round(elapsed, 6),
            "peak_rss_kib": usage.ru_maxrss,
            "stdout": lines,
        }
        problems = []
        if timed_out or elapsed > seconds:
            problems.append("wall_time")
        if usage.ru_maxrss > mib * 1024:
            problems.append("peak_rss")
        if child.returncode:
            problems.append("exit")
            stderr.seek(0)
            outcome["stderr"] = stderr.read().decode("utf-8", errors="replace")[-2000:]
        if lines != list(map(str, expected)):
            problems.append("output")
        outcome["failures"] = problems
        return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="write the full JSON record here")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("this protocol specifies Linux wait4 RSS units")
    env = os.environ.copy()
    # Resolve relative path entries before changing to the fixture directory.
    entries = [str(Path(p).resolve()) for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
    env["PYTHONPATH"] = os.pathsep.join([str(REPO), *entries])
    for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "BLIS_NUM_THREADS"):
        env[key] = "1"
    cpu = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")), platform.machine())
    # git is optional for release source archives.
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    report = {
        "protocol_sha256": hashlib.sha256((HERE / "PROTOCOL.md").read_bytes()).hexdigest(),
        "checkout_commit": commit,
        "platform": platform.platform(),
        "cpu": cpu,
        "python": platform.python_version(),
        "packages": {p: package_version(p) for p in ("numpy", "scipy", "pandas")},
        "workloads": {},
    }
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        write_csv(directory / "ledger.csv")
        for name, seconds, mib, expected in CASES:
            trials = []
            for sequence in (("B", "Python"), ("Python", "B"), ("B", "Python")):
                for language in sequence:
                    if language == "B":
                        command = [sys.executable, "-m", "b_lang.cli", "run", str(HERE / (name + ".bee"))]
                    else:
                        command = [sys.executable, str(HERE / (name + ".py"))]
                    trial = measure(command, directory, env, seconds, mib, expected)
                    trials.append({"language": language, **trial})
            category = "passed" if all(not r["failures"] for r in trials) else "failed"
            if any("ModuleNotFoundError" in r.get("stderr", "") or "No module named" in r.get("stderr", "") for r in trials):
                category = "unavailable"
            report["workloads"][name] = {
                "status": category, "budget_seconds": seconds, "budget_mib": mib,
                "expected": expected, "runs": trials,
            }
    result = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.write_text(result, encoding="utf-8")
    else:
        sys.stdout.write(result)
    return 0 if all(case["status"] == "passed" for case in report["workloads"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
