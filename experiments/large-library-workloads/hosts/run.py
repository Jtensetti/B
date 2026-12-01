"""Reproduce the registered cross-host workloads on 64-bit Linux."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PAGE_KIB = os.sysconf("SC_PAGE_SIZE") // 1024
MAX_SECONDS = 12
MAX_RSS_KIB = 512 * 1024


def fixtures(name):
    if name == "semver":
        indices = ((i * 8191) % 131072 for i in range(131072))
        tags = ",".join(f"{j // 65536}.{(j // 256) % 256}.{j % 256}" for j in indices)
        return tags.encode() + b"\n", b"1.127.255\n", b"0.0.0\n", b"0.0.0\n"
    if name == "regex":
        return b"A=0123;B=987;C=z;" * 262144 + b"\n", b"A=#;B=#;C=z;" * 262144 + b"\n", b"A=2;\n", b"A=#;\n"
    return "\u00c5e\u0301\U0001f642".encode() * 524288 + b"\n", b"2097152\n", b"a\n", b"1\n"


def rss_tree(pid):
    children = {}
    rss = {}
    for path in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = path.read_text().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError, PermissionError, UnicodeDecodeError):
            continue
        child = int(path.parent.name)
        children.setdefault(int(fields[1]), []).append(child)
        rss[child] = int(fields[21]) * PAGE_KIB
    active = [pid]
    total = 0
    while active:
        child = active.pop()
        total += rss.get(child, 0)
        active.extend(children.get(child, []))
    return total


def execute(command, cwd):
    return subprocess.check_output(command, cwd=cwd, stderr=subprocess.STDOUT, text=True, timeout=180).strip()


def direct_caller(name, work):
    if name == "semver":
        modules = REPO / "experiments" / "node-interop" / "node_modules"
        (work / "node_modules").symlink_to(modules)
        version = execute(["node", "-p", "require('semver/package.json').version"], work)
        if version != "7.8.5" or not (modules / "semver").is_dir():
            raise ValueError(f"Expected local locked semver 7.8.5, found {version}")
        shutil.copy(HERE / "semver.cjs", work)
        return ["node", "semver.cjs"], {"node": execute(["node", "--version"], work), "semver": version}
    if name == "regex":
        shutil.copytree(HERE / "regex", work / "regex")
        execute(["dotnet", "build", "regex/RegexDirect.csproj", "-c", "Release", "-o", "build",
                 "--disable-build-servers"], work)
        return ["dotnet", "build/RegexDirect.dll"], {"sdk": execute(["dotnet", "--version"], work),
                                                     "runtimes": execute(["dotnet", "--list-runtimes"], work).splitlines()}
    execute(["go", "build", "-trimpath", "-o", "runes", str(HERE / "runes.go")], work)
    return [str(work / "runes")], {"go": execute(["go", "version"], work)}


def measure(command, work, fixture, expected):
    failures = []
    with fixture.open("rb") as stdin, tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        start = time.monotonic()
        proc = subprocess.Popen(command, cwd=work, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True)
        peak = 0
        while proc.poll() is None:
            peak = max(peak, rss_tree(proc.pid))
            if time.monotonic() - start > MAX_SECONDS:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                failures.append("timeout")
                break
            time.sleep(0.01)
        elapsed = time.monotonic() - start
        stdout.seek(0)
        output = stdout.read()
        if proc.returncode:
            failures.append("exit")
        if elapsed > MAX_SECONDS:
            failures.append("wall_time")
        if not peak or peak > MAX_RSS_KIB:
            failures.append("sampled_rss")
        if output != expected:
            failures.append("output")
        stderr.seek(0)
        return {"elapsed_seconds": round(elapsed, 6), "sampled_tree_rss_kib": peak, "exit": proc.returncode,
                "stdout_bytes": len(output), "stdout_sha256": hashlib.sha256(output).hexdigest(),
                "stderr_tail": stderr.read().decode(errors="replace")[-800:], "failures": failures}


def collect(name, work):
    work.mkdir()
    bee = shutil.copy(HERE / f"{name}.bee", work)
    direct, versions = direct_caller(name, work)
    commands = {"B": [sys.executable, "-m", "b_lang.cli", "run", str(bee)], "direct": direct}
    data, expected, small_input, small_output = fixtures(name)
    for command in commands.values():
        warm = subprocess.run(command, cwd=work, input=small_input, capture_output=True, timeout=180, check=True)
        if warm.stdout != small_output:
            raise ValueError(f"Unexpected warmup output {warm.stdout[:150]!r}")
    fixture = work / "input.txt"
    fixture.write_bytes(data)
    runs = []
    for caller in ["B", "direct", "direct", "B", "B", "direct"]:
        runs.append({"caller": caller, **measure(commands[caller], work, fixture, expected)})
    return {"status": "failed" if any(r["failures"] for r in runs) else "passed", "versions": versions,
            "stdin_bytes": len(data), "stdin_sha256": hashlib.sha256(data).hexdigest(),
            "expected_stdout_sha256": hashlib.sha256(expected).hexdigest(), "runs": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if sys.platform != "linux" or sys.maxsize < 2**32:
        parser.error("this protocol uses procfs on 64-bit Linux")
    os.environ["PYTHONPATH"] = os.pathsep.join([str(REPO), os.environ.get("PYTHONPATH", "")])
    results = {"protocol_sha256": hashlib.sha256((HERE / "PROTOCOL.md").read_bytes()).hexdigest(),
               "checkout_commit": execute(["git", "rev-parse", "HEAD"], REPO), "platform": platform.platform(),
               "python": platform.python_version(), "max_seconds": MAX_SECONDS, "max_rss_kib": MAX_RSS_KIB,
               "workloads": {}}
    with tempfile.TemporaryDirectory() as temp:
        for name in ("semver", "regex", "runes"):
            try:
                results["workloads"][name] = collect(name, Path(temp) / name)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                details = getattr(error, "stderr", None) or getattr(error, "output", None) or ""
                if isinstance(details, bytes):
                    details = details.decode(errors="replace")
                results["workloads"][name] = {"status": "setup_failed", "reason": str(error), "detail": details[-1200:]}
    report = json.dumps(results, indent=2) + "\n"
    if args.out:
        args.out.write_text(report)
    else:
        sys.stdout.write(report)
    return int(any(r["status"] != "passed" for r in results["workloads"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
