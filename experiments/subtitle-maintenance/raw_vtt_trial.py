"""Match a raw-from-stdin Bee/Hive subtitle audit to an independent oracle."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from check import findings, load_policy, read_cues
from vtt_preservation import ORIGINAL

HERE = Path(__file__).resolve().parent


def clock(ms):
    h, remain = divmod(ms, 3600000)
    m, remain = divmod(remain, 60000)
    s, f = divmod(remain, 1000)
    return f"{h:02}:{m:02}:{s:02}.{f:03}"


def generated(count):
    rng = random.Random(20261204)
    start = 0
    blocks = ["WEBVTT"]
    payloads = ("Gå-här.", "a--b c", "Ja, nej!", "<i>[applåder]</i>", "a’a-a-a",
                "<v Lee>Vi går.</v>\nOch börjar om.", "Kolla här nu.", "L’été")
    for i in range(count):
        start += rng.choice((0, 79, 80, 81, 200, 300, 500, 700, 1000))
        length = rng.choice((-1, 0, 1, 549, 550, 551, 749, 750, 751, 999, 1000, 1001, 2100))
        identifier = "" if i % 4 == 0 else f"cue-{i + 1}\n"
        opt = " align:start" if i % 5 == 0 else ""
        blocks.append(f"{identifier}{clock(start)} --> {clock(max(0, start + length))}{opt}\n{payloads[i % len(payloads)]}")
    return "\n\n".join(blocks) + "\n"


def want(data, policy):
    return [{"line": c.line, "id": c.name or "-", "issue": issue}
            for c, issue in findings(read_cues(data.decode()), policy)]


def verify(bvm, rust, pairs, rows):
    policy = load_policy("python", 2)
    with tempfile.TemporaryDirectory(prefix="bee-raw-vtt-") as work:
        root = Path(work)
        author, target = root / "author", root / "recipient"
        author.mkdir()
        target.mkdir()
        for source in ("raw-vtt-audit.bee", "vtt_profile.bee", "rev2.bee"):
            shutil.copy2(HERE / source, author)
        native = target / ("audit.exe" if sys.platform == "win32" else "audit")
        hive = target / "audit.hive"
        sizes, build_times = {}, {}
        for kind, output in (("native", native), ("hive", hive)):
            before = perf_counter_ns()
            subprocess.run([bvm, "build", author / "raw-vtt-audit.bee", "--edition", "0.38",
                            "--target", kind, "-o", output], check=True)
            build_times[kind] = round((perf_counter_ns() - before) / 1e6, 2)
            sizes[kind] = output.stat().st_size
        recompiled = root / "again.hive"
        subprocess.run([bvm, "build", author / "raw-vtt-audit.bee", "--edition", "0.38",
                        "--target", "hive", "-o", recompiled], check=True)
        assert hive.read_bytes() == recompiled.read_bytes()
        digest = hashlib.sha256(hive.read_bytes()).hexdigest()
        recompiled.unlink()
        recipient = Path(shutil.copy2(bvm, target / bvm.name))
        shutil.rmtree(author)
        env = {"PATH": "", "HOME": str(target), "BPACK_CACHE": str(target / "cache")}
        if sys.platform == "win32":
            env["SystemRoot"] = os.environ["SystemRoot"]
        commands = {"native": [native], "hive": [recipient, "run", hive]}
        if rust is not None:
            compare = Path(shutil.copy2(rust, target / ("rust.exe" if sys.platform == "win32" else "rust")))
            commands["rust"] = [compare]
            sizes["rust"] = compare.stat().st_size

        def run(command, data, expected, cwd=target, process_env=env):
            start = perf_counter_ns()
            result = subprocess.run(command, input=data, cwd=cwd, env=process_env,
                                    capture_output=True, timeout=30)
            duration = (perf_counter_ns() - start) / 1e6
            if expected is None:
                assert result.returncode == 1 and not result.stdout and result.stderr, result
            else:
                assert result.returncode == 0 and not result.stderr, result
                assert json.loads(result.stdout) == expected, command
            return duration

        lecture = (HERE / "lecture.vtt").read_bytes()
        fixtures = [lecture, ORIGINAL.encode(), ("\ufeff" + ORIGINAL.replace("\n", "\r\n")).encode(),
                    generated(262).encode(), b"WEBVTT\n"]
        invalid = [b"", b"WEBVTT\nbad header", ORIGINAL.replace("00:00:00.919", "00:00:60.919").encode(),
                   ORIGINAL.replace("00:00:01.700", "00:00:00.700").encode(),
                   ORIGINAL.replace("Nu börjar.", "Nu &amp; börjar.").encode(),
                   ORIGINAL.replace("Nu börjar.", "中文").encode(),
                   ORIGINAL.replace("<i>[applåder]</i>", "<i[applåder]").encode()]
        def one_cue(timing, text=b"Test."):
            return b"WEBVTT\n\nidentifier\n" + timing + b"\n" + text + b"\n"

        fixtures.extend([
            one_cue(b"59:59.999\t-->\t999999999:59:59.999 align:start"),
            one_cue(b"00:00.001 --> 00:00.002", b"first line\nsecond line"),
        ])
        invalid.extend([
            one_cue(b"00:00.001 --> 00:00.002", b"first line\n00:01.000 --> 00:02.000"),
            one_cue(b"00:00.001--> 00:00.002"),
            one_cue(b"00:00.001 --> 00:00.002 --> 00:00.003"),
            one_cue(b"0:00:00.001 --> 00:00.002"),
            one_cue(b"1000000000:00:00.001 --> 00:00.002"),
            one_cue(b"00:00.+01 --> 00:00.002"),
            b"WEBVTT\n\norphaned-identifier\n\n00:00.000 --> 00:00.500\nhey\n",
        ])
        for command in commands.values():
            for data in fixtures:
                run(command, data, want(data, policy))
            for bad in invalid:
                run(command, bad, None)
        print(f"Raw WebVTT: {len(fixtures)} valid and {len(invalid)} rejected inputs agreed; same Hive SHA-256 {digest}")
        print("Bytes by delivery:", sizes, "Hive additionally needs the separately installed Bee reader")
        print("Bee app builds with a prebuilt compiler, ms:", build_times)
        if pairs:
            rng = random.Random(1729)
            for label, data in [("startup plus empty file", b"WEBVTT\n"), ("262 raw cues", fixtures[3]),
                                (f"{rows:,} raw cues", generated(rows).encode())]:
                expected = want(data, policy)
                samples = {key: [] for key in commands}
                for i in range(pairs):
                    order = list(commands)
                    rng.shuffle(order)
                    for key in order:
                        cache = str(target / f"cache-{label[:3]}-{key}-{i}")
                        ms = run(commands[key], data, expected, process_env={**env, "BPACK_CACHE": cache})
                        samples[key].append(ms)
                print(label, "cold median ms:", {key: round(statistics.median(vals), 2)
                                                 for key, vals in samples.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--rust", type=Path)
    parser.add_argument("--pairs", type=int, default=0)
    parser.add_argument("--rows", type=int, default=25000)
    args = parser.parse_args()
    if args.pairs < 0 or args.rows < 1:
        parser.error("nonnegative pairs and positive rows are required")
    verify(args.bvm.resolve(strict=True), args.rust, args.pairs, args.rows)
