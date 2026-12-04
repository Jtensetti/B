"""Compare independent Bee and Rust executables, not a hosted library call."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import signal
import statistics
import subprocess
import sys
import tempfile


def build_meter(directory):
    meter = directory / "meter"
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    Path(__file__).with_name("meter.c"), "-o", meter], check=True)
    return meter


def observe(meter, binary, data, recipient, timeout=30):
    metrics = recipient / "meter.txt"
    metrics.unlink(missing_ok=True)
    with open(data, "rb") as source, tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen([meter, metrics, binary], stdin=source, stdout=output, stderr=errors,
                              cwd=recipient, env={"PATH": "", "HOME": str(recipient)},
                              start_new_session=True) as proc:
            try:
                code = proc.wait(timeout)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                raise
        output.seek(0)
        errors.seek(0)
        stdout, stderr = output.read(), errors.read()
    if not metrics.is_file():
        raise RuntimeError(f"meter failed without writing metrics (exit {code}): {stderr!r}")
    ms, rss = metrics.read_text(encoding="ascii").split()
    return code, stdout, stderr, {"completion_ms": float(ms), "peak_process_rss_kib": int(rss)}


def oracle(rows):
    report = {"rows": len(rows), "settled_count": 0, "settled_cents": 0,
              "pending_count": 0, "pending_cents": 0}
    for entry in rows:
        status = entry["status"]
        report[status + "_count"] += 1
        report[status + "_cents"] += entry["amount_cents"]
    return report


def accepted(result, want):
    code, stdout, stderr, _ = result
    assert code == 0 and not stderr and json.loads(stdout) == want, result


def compare(binaries, rows, pairs):
    rng = random.Random(20261204)
    records = [{"amount_cents": (i * 98999 + 17) % 10**12,
                "status": "pending" if i % 4 == 0 else "settled"}
               for i in range(rows)]
    valid = [[], [{"amount_cents": 10**12, "status": "settled"},
                  {"amount_cents": 250, "status": "pending"}], records]
    rejected = [b"[", b"[] []", b'[{"amount_cents":"1","status":"settled"}]',
                b'[{"amount_cents":-1,"status":"settled"}]', b'[{"amount_cents":1,"status":"unknown"}]',
                b'[{"amount_cents":1000000000001,"status":"settled"}]',
                b'[{"amount_cents":1.5,"status":"settled"}]',
                b'[{"status":"settled"}]']
    with tempfile.TemporaryDirectory(prefix="bee-replacement-") as directory:
        root = Path(directory)
        meter = build_meter(root)
        data = root / "input.json"
        recipient = root / "recipient"
        recipient.mkdir()
        isolated = {}
        for arm, path in binaries.items():
            dest = recipient / arm
            dest.write_bytes(path.resolve(strict=True).read_bytes())
            dest.chmod(0o700)
            isolated[arm] = dest
        for arm, binary in isolated.items():
            for sample in valid:
                data.write_text(json.dumps(sample, separators=(",", ":")), encoding="utf-8")
                accepted(observe(meter, binary, data, recipient), oracle(sample))
            for bad in rejected:
                data.write_bytes(bad)
                result = observe(meter, binary, data, recipient)
                assert result[0] == 1 and not result[1] and result[2], (arm, bad, result)
        data.write_text(json.dumps(records, separators=(",", ":")), encoding="utf-8")
        fingerprint = hashlib.sha256(data.read_bytes()).hexdigest()
        want = oracle(records)
        samples = []
        for _ in range(pairs):
            order = list(isolated)
            rng.shuffle(order)
            pair = {"order": order}
            for arm in order:
                result = observe(meter, isolated[arm], data, recipient)
                accepted(result, want)
                pair[arm] = result[3]
            samples.append(pair)
    return {
        "rows": rows, "input_sha256": fingerprint,
        "distinct_acceptance_cases": len(valid) + len(rejected),
        "bytes": {arm: p.stat().st_size for arm, p in binaries.items()},
        "medians": {arm: {
            metric: statistics.median(row[arm][metric] for row in samples)
            for metric in samples[0][arm]} for arm in binaries},
        "samples": samples,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bee", type=Path)
    parser.add_argument("rust", type=Path)
    parser.add_argument("--bee-summary", type=Path)
    parser.add_argument("--rows", type=int, default=25000)
    parser.add_argument("--pairs", type=int, default=7)
    args = parser.parse_args()
    if sys.platform != "linux" or not 1 <= args.rows <= 1_000_000 or args.pairs < 1:
        parser.error("Linux is required; choose 1–1,000,000 rows and at least one pair")
    arms = {"bee": args.bee, "rust": args.rust}
    if args.bee_summary:
        arms["bee_summary"] = args.bee_summary
    print(json.dumps(compare(arms, args.rows, args.pairs), indent=2))
