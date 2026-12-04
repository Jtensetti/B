"""Checker-only comparison on a deterministic Bee project-shaped stress case."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import re
import signal
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter_ns, sleep


ROOT = Path(__file__).resolve().parents[2]
EDITION = "0.38"
# These expectations are fixed before timing. Both checkers stop at the first
# type error, so single-error controls cannot be masked by an earlier call.
CASES = {
    "valid": None,
    "one-early": ("Text", "Int"),
    "one-late": ("Text", "Int"),
    "shared-signature": ("Text", "Int"),
}
EXPECTED = {
    "reference": re.compile(r"E_TYPE: argument 1 to shared: expected Text, got Int"),
    "standalone": re.compile(r"E_TYPE: expected Text, found Int"),
}


def source(case, count):
    if case == "valid":
        lines = ["fn shared(value: Int) -> Int = value + 1"]
    else:
        lines = ["fn shared(value: Text) -> Int = 0"]
    if case in ("one-early", "one-late"):
        lines.append("fn shared_int(value: Int) -> Int = value + 1")
    for i in range(count):
        hit = (case == "one-early" and i == 0) or (case == "one-late" and i == count - 1)
        callee = "shared" if case in ("valid", "shared-signature") or hit else "shared_int"
        lines.append(f"fn handler_{i}(value: Int) -> Int = {callee}(value) + {i}")
    lines.append(f"print handler_{count - 1}(4)")
    return "\n".join(lines) + "\n"


def verify(name, case, result):
    if CASES[case] is None:
        if result.returncode or result.stderr:
            raise RuntimeError(f"{name} rejected {case}: {result.stderr}")
    elif result.returncode != 1 or not EXPECTED[name].search(result.stderr):
        raise RuntimeError(f"{name} returned the wrong diagnostic for {case}: {result.stderr}")


def process_sample(command, root, timeout=90):
    # wait4 reports the greatest per-process RSS, not a simultaneous sum
    # across the reference wrapper and its worker. Linux units are KiB.
    with tempfile.TemporaryFile(dir=root) as stdout, tempfile.TemporaryFile(dir=root) as stderr:
        start = perf_counter_ns()
        with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                              stdout=stdout, stderr=stderr, start_new_session=True) as proc:
            while True:
                pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
                if pid:
                    proc.returncode = os.waitstatus_to_exitcode(status)
                    break
                if (perf_counter_ns() - start) / 1e9 >= timeout:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                    raise subprocess.TimeoutExpired(command, timeout)
                sleep(0.001)
            elapsed = (perf_counter_ns() - start) / 1e6
        stderr.seek(0)
        result = subprocess.CompletedProcess(command, proc.returncode,
                                             stderr=stderr.read().decode("utf-8", errors="replace"))
    return result, {"wall_ms": elapsed, "peak_process_rss_kib": usage.ru_maxrss}


def measure(engine, count, repeats):
    commands = {
        "reference": ([sys.executable, "-m", "b_lang.cli", "check"], ["--strict"]),
        "standalone": ([str(engine.resolve(strict=True)), "check"], []),
    }
    rng = random.Random(20261204)
    samples = {case: [] for case in CASES}
    with tempfile.TemporaryDirectory(prefix="bee-check-scale-") as directory:
        root = Path(directory)
        paths = {case: root / f"{case}.bee" for case in CASES}
        for case, path in paths.items():
            path.write_text(source(case, count), encoding="utf-8")

        def run(name, case):
            launcher, flags = commands[name]
            command = [*launcher, str(paths[case]), "--edition", EDITION, *flags]
            result, sample = process_sample(command, root)
            verify(name, case, result)
            return sample

        for case in CASES:
            for name in commands:
                run(name, case)

        for _ in range(repeats):
            order = list(CASES)
            rng.shuffle(order)
            for case in order:
                arms = list(commands)
                rng.shuffle(arms)
                pair = {"order": arms}
                for name in arms:
                    pair[name] = run(name, case)
                samples[case].append(pair)
        fingerprints = {case: hashlib.sha256(path.read_bytes()).hexdigest() for case, path in paths.items()}
    return {
        "edition": EDITION, "generated_handlers": count, "fixture_sha256": fingerprints,
        "medians": {case: {name: {
            metric: statistics.median(row[name][metric] for row in rows)
            for metric in rows[0][name]} for name in commands} for case, rows in samples.items()},
        "samples": samples,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("--handlers", type=int, default=1200)
    parser.add_argument("--pairs", type=int, default=5)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("this RSS probe uses Linux wait4 accounting")
    if args.handlers < 2 or args.pairs < 1:
        parser.error("Use at least two handlers and one pair")
    print(json.dumps(measure(args.engine, args.handlers, args.pairs), indent=2))
