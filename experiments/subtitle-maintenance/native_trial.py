"""Compare the released subtitle policy in standalone Bee, Hive, and Rust."""
import argparse
import json
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import tempfile
from time import perf_counter_ns

from oracle import boundary_cases

FIELDS = ("start", "end", "spoken_until", "effect_until", "words", "effect")


def encode(cases):
    return json.dumps([dict(zip(FIELDS, args, strict=True)) for args, _ in cases],
                      separators=(",", ":")).encode()


def verify(commands, samples, rows, pairs, recipient):
    env = {"PATH": "", "HOME": str(recipient), "BPACK_CACHE": str(recipient / "cache")}

    def call(command, payload, expected):
        before = perf_counter_ns()
        result = subprocess.run(command, input=payload, capture_output=True,
                                cwd=recipient, env=env, timeout=30)
        elapsed_ms = (perf_counter_ns() - before) / 1e6
        if expected is None:
            assert result.returncode == 1 and not result.stdout and result.stderr, result
        else:
            assert result.returncode == 0 and not result.stderr, result
            assert json.loads(result.stdout) == expected, command
        return elapsed_ms

    errors = (b"[", b"[] []", b"[{}]", b'[{"start":0,"end":550,"spoken_until":0,'
              b'"effect_until":0,"words":1,"effect":0}]',
              b'[{"start":0,"end":550,"spoken_until":0,"effect_until":0,'
              b'"words":-1,"effect":false}]')
    grid = encode(samples), [issue for _, issue in samples]
    for command in commands.values():
        call(command, b"[]", [])
        call(command, *grid)
        for bad in errors:
            call(command, bad, None)

    workload = (samples * ((rows + len(samples) - 1) // len(samples)))[:rows]
    payload, expected = encode(workload), [issue for _, issue in workload]
    rng = random.Random(20261204)
    times = {key: [] for key in commands}
    for _ in range(pairs):
        order = list(commands)
        rng.shuffle(order)
        for key in order:
            times[key].append(call(commands[key], payload, expected))
    return {"policy_cases": len(samples), "bad_inputs": len(errors), "rows": rows,
            "elapsed_ms": times, "median_ms": {k: statistics.median(v) for k, v in times.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bee", "engine", "hive", "rust"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--rows", type=int, default=25000)
    parser.add_argument("--pairs", type=int, default=7)
    args = parser.parse_args()
    if not 1 <= args.rows <= 1_000_000 or args.pairs < 1:
        parser.error("choose 1–1,000,000 cues and at least one pair")
    cases = list(boundary_cases(2))
    with tempfile.TemporaryDirectory(prefix="bee-subtitle-recipient-") as directory:
        root = Path(directory)
        copied = {name: Path(shutil.copy2(getattr(args, name), root / (name + getattr(args, name).suffix)))
                  for name in ("bee", "engine", "hive", "rust")}
        commands = {"bee": [copied["bee"]], "hive": [copied["engine"], "run", copied["hive"]],
                    "rust": [copied["rust"]]}
        print(json.dumps(verify(commands, cases, args.rows, args.pairs, root), indent=2))


if __name__ == "__main__":
    main()
