"""Reproduce the supplemental Rust workload using the cross-host sampling method."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run import execute, measure, MAX_SECONDS, MAX_RSS_KIB, REPO


def collect(directory):
    execute(["rustc", "--edition=2021", "-O", str(HERE / "replace.rs"), "-o", "replace"], directory)
    callers = {"B": [sys.executable, "-m", "b_lang.cli", "run", str(HERE / "replace.bee")],
               "direct": [str(directory / "replace")]}
    record = "id=\U0001f980/\u00c5;note=\U0001f980/A\u030a;".encode()
    answer = "id=OK;note=\U0001f980/A\u030a;".encode()
    for command in callers.values():
        warm = subprocess.run(command, cwd=directory, input=record + b"\n", capture_output=True,
                              timeout=180, check=True)
        if warm.stdout != answer + b"\n":
            raise ValueError(f"Wrong one-record warmup output {warm.stdout[:150]!r}")
    fixture = directory / "input.txt"
    data = record * 262144 + b"\n"
    fixture.write_bytes(data)
    expected = answer * 262144 + b"\n"
    runs = []
    for caller in ["B", "direct", "direct", "B", "B", "direct"]:
        runs.append({"caller": caller, **measure(callers[caller], directory, fixture, expected)})
    return {"status": "failed" if any(r["failures"] for r in runs) else "passed", "runs": runs,
            "stdin_bytes": len(data), "stdin_sha256": hashlib.sha256(data).hexdigest(),
            "expected_stdout_sha256": hashlib.sha256(expected).hexdigest()}


def failure_lines(results):
    if results["status"] == "setup_failed":
        yield "Rust comparison setup failed: " + results["reason"]
        return
    for index, run in enumerate(results.get("runs", ()), 1):
        failures = run["failures"]
        if failures:
            reasons = ", ".join(
                "sampled_rss (no sample; memory result is invalid)"
                if name == "sampled_rss" and not run["sampled_tree_rss_kib"] else name
                for name in failures
            )
            yield (f"Rust comparison run {index} ({run['caller']}): {reasons}; "
                   f"exit={run['exit']}, elapsed={run['elapsed_seconds']:.6f}s, "
                   f"tree_rss={run['sampled_tree_rss_kib']} KiB, "
                   f"stdout_sha256={run['stdout_sha256']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if sys.platform != "linux" or sys.maxsize < 2**32:
        parser.error("this protocol uses procfs on 64-bit Linux")
    os.environ["PYTHONPATH"] = os.pathsep.join([str(REPO), os.environ.get("PYTHONPATH", "")])
    results = {"protocol_sha256": hashlib.sha256((HERE / "PROTOCOL.md").read_bytes()).hexdigest(),
               "checkout_commit": execute(["git", "rev-parse", "HEAD"], REPO), "platform": platform.platform(),
               "python": platform.python_version(), "max_seconds": MAX_SECONDS, "max_rss_kib": MAX_RSS_KIB}
    try:
        results["rustc"] = execute(["rustc", "--version"], REPO)
        with tempfile.TemporaryDirectory() as temp:
            results.update(collect(Path(temp)))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", None) or getattr(error, "output", None) or ""
        if isinstance(detail, bytes):
            detail = detail.decode(errors="replace")
        results.update(status="setup_failed", reason=str(error), detail=detail[-1200:])
    report = json.dumps(results, indent=2) + "\n"
    if args.out:
        args.out.write_text(report)
        for line in failure_lines(results):
            print(line, file=sys.stderr)
    else:
        sys.stdout.write(report)
    return int(results["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
