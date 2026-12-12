"""Check ordered, stateful subtitle policy against the independent reference."""
import argparse
import json
import random
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from check import Cue, findings, load_policy, read_cues

HERE = Path(__file__).resolve().parent


def payload(rows):
    return json.dumps([{"line": c.line, "id": c.name, "start": c.start, "end": c.end,
                        "words": c.words, "effect": c.effect} for c in rows],
                      separators=(",", ":")).encode()


def expected(rows, policy):
    return [{"line": cue.line, "id": cue.name or "-", "issue": issue}
            for cue, issue in findings(iter(rows), policy)]


def generated(count):
    rng = random.Random(20261204)
    start = 0
    for i in range(count):
        start += rng.choice((0, 79, 80, 81, 200, 300, 500, 700, 1000))
        length = rng.choice((-1, 0, 1, 549, 550, 551, 749, 750, 751, 999, 1000, 1001, 2100))
        yield Cue(i + 1, "" if i % 4 == 0 else str(i), start, max(0, start + length),
                  i % 4, i % 13 == 0)


def verify(bvm, pairs, rust=None):
    policy = load_policy("python", 2)
    lecture = list(read_cues((HERE / "lecture.vtt").read_text(encoding="utf-8")))
    edge = [
        Cue(1, "long speech", 0, 2000, 4, False),
        Cue(2, "short nested", 100, 101, 1, False),
        Cue(3, "sound", 200, 900, 0, True),
        Cue(4, "reversed", 400, 390, 2, True),
        Cue(5, "", 1919, 2469, 1, False),
        Cue(6, "", 1920, 2470, 2, False),
        Cue(7, "boundary", 2470, 3220, 0, True),
    ]
    with tempfile.TemporaryDirectory(prefix="bee-stateful-audit-") as directory:
        root = Path(directory)
        author, target = root / "author", root / "recipient"
        author.mkdir()
        target.mkdir()
        for source in ("stateful-audit.bee", "rev2.bee"):
            shutil.copy2(HERE / source, author)
        native = target / ("audit.exe" if sys.platform == "win32" else "audit")
        hive = target / "audit.hive"
        for kind, output in (("native", native), ("hive", hive)):
            subprocess.run([bvm, "build", author / "stateful-audit.bee", "--edition", "0.38",
                            "--target", kind, "-o", output], check=True)
        recipient = Path(shutil.copy2(bvm, target / bvm.name))
        shutil.rmtree(author)
        env = {"PATH": "", "HOME": str(target), "BPACK_CACHE": str(target / "cache")}
        if sys.platform == "win32":
            import os
            env["SystemRoot"] = os.environ["SystemRoot"]

        def run(command, data, want):
            start = perf_counter_ns()
            result = subprocess.run(command, input=data, cwd=target, env=env,
                                    capture_output=True, timeout=30)
            wall_ms = (perf_counter_ns() - start) / 1e6
            if want is None:
                assert result.returncode == 1 and not result.stdout and result.stderr, result
            else:
                assert result.returncode == 0 and not result.stderr, result
                assert json.loads(result.stdout) == want, command
            return wall_ms

        commands = {"native": [native], "hive": [recipient, "run", hive]}
        if rust is not None:
            commands["rust"] = [Path(shutil.copy2(rust, target / ("rust.exe" if sys.platform == "win32" else "rust")))]
        for command in commands.values():
            for rows in ([], lecture, edge, list(generated(2048))):
                run(command, payload(rows), expected(rows, policy))
            for bad in (b"[", payload(edge[::-1]), payload([Cue(1, "", 0, 20, -1, False)])):
                run(command, bad, None)
        assert len(expected(lecture, policy)) == 4
        print("Lecture, 7 state edges, 2,048 generated cues and malformed inputs agree with the reference")
        if pairs:
            rows = list(generated(25000))
            data, want = payload(rows), expected(rows, policy)
            randomizer = random.Random(1729)
            samples = {key: [] for key in commands}
            for _ in range(pairs):
                order = list(commands)
                randomizer.shuffle(order)
                for key in order:
                    samples[key].append(run(commands[key], data, want))
            print("25,000 normalized cues, median end-to-end ms:", {
                key: round(statistics.median(values), 2) for key, values in samples.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--pairs", type=int, default=0)
    parser.add_argument("--rust", type=Path, help="optionally compare a separately built Rust executable")
    args = parser.parse_args()
    if args.pairs < 0:
        parser.error("pair count cannot be negative")
    verify(args.bvm.resolve(strict=True), args.pairs, args.rust)
