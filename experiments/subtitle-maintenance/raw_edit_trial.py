"""Measure ordinary edit/recheck latency with warm Cargo dev artifacts."""
import argparse
import json
from pathlib import Path
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

from raw_build_trial import HERE, watch


def changed(source, before, after):
    assert source.count(before) == 1, before
    return source.replace(before, after)


def edit_suite(bvm, cargo, toolchain, pairs):
    with tempfile.TemporaryDirectory(prefix="bee-raw-edit-") as work:
        root = Path(work)
        meter = root / "meter"
        subprocess.run(["cc", "-std=c11", "-O2", HERE / "resource_meter.c", "-o", meter],
                       check=True, timeout=30)
        bee, rust = root / "bee", root / "rust"
        bee.mkdir()
        for name in ("raw-vtt-audit.bee", "vtt_profile.bee", "rev2.bee"):
            shutil.copyfile(HERE / name, bee / name)
        shutil.copytree(HERE / "native-baseline", rust, ignore=shutil.ignore_patterns("target"))
        bee_main, bee_mod, rust_main = bee / "raw-vtt-audit.bee", bee / "vtt_profile.bee", rust / "src/bin/raw_vtt.rs"
        bee_good = bee_main.read_text(encoding="utf-8")
        profile_good = bee_mod.read_text(encoding="utf-8")
        rust_good = rust_main.read_text(encoding="utf-8")
        changes = {
            "bee": {"cwd": bee, "cmd": [bvm, "check", bee_main, "--edition", "0.38"],
                    "edit": (bee_mod, profile_good, changed(profile_good, "tally(h) <= 9", "tally(h) <= (8 + 1)")),
                    "bad": (bee_main, bee_good, changed(bee_good, 'assert vtt.header_ok(lines[0] ?? "")', "assert vtt.header_ok(42)")),
                    "diagnostic": ("E_TYPE", bee_good[:bee_good.index("assert vtt.header_ok")].count("\n") + 1)},
            "rust": {"cwd": rust,
                     "cmd": [cargo, "+" + toolchain, "check", "--quiet", "--offline", "--locked", "--bin", "raw_vtt"],
                     "edit": (rust_main, rust_good, changed(rust_good, "(2..=9)", "(2..=(8 + 1))")),
                     "bad": (rust_main, rust_good, changed(rust_good, "let result = audit(parse(&input)?)?;",
                                                                           "let _ = millis(42); let result = audit(parse(&input)?)?;")),
                     "diagnostic": ("E0308", rust_good[:rust_good.index("let result = audit")].count("\n") + 1)},
        }

        def checked_report(c, verify_fresh=None):
            switches = ["--message-format=json"] if verify_fresh is not None else []
            done = subprocess.run([*c["cmd"], *switches], cwd=c["cwd"],
                                  capture_output=True, text=True, timeout=120)
            assert done.returncode == 0, done
            if verify_fresh is not None:
                rows = [json.loads(line) for line in done.stdout.splitlines()]
                app = [row for row in rows if row.get("reason") == "compiler-artifact"
                       and row["target"]["name"] == "raw_vtt"]
                assert len(app) == 1 and app[0]["fresh"] == verify_fresh, app
                deps = [row for row in rows if row.get("reason") == "compiler-artifact"
                        and row["target"]["name"] == "serde_json"]
                assert deps and all(row["fresh"] for row in deps), deps

        for c in changes.values():
            checked_report(c)
        rust_case = changes["rust"]
        checked_report(rust_case, verify_fresh=True)
        edit_path, original, edit = rust_case["edit"]
        edit_path.write_text(edit, encoding="utf-8")
        checked_report(rust_case, verify_fresh=False)
        edit_path.write_text(original, encoding="utf-8")
        checked_report(rust_case)

        arms = ("unchanged", "source-edit", "wrong-argument", "repaired")
        results = {lang: {arm: [] for arm in arms} for lang in changes}
        rng = random.Random(543)
        for _ in range(pairs):
            order = [(lang, arm) for lang in changes for arm in arms]
            rng.shuffle(order)
            for lang, arm in order:
                c = changes[lang]
                checked_report(c)  # Warm the same known-good source before every arm.
                if arm == "source-edit":
                    path, clean, mutated = c["edit"]
                    assert path.read_text(encoding="utf-8") == clean
                    path.write_text(mutated, encoding="utf-8")
                if arm in ("wrong-argument", "repaired"):
                    path, clean, mutated = c["bad"]
                    assert path.read_text(encoding="utf-8") == clean
                    path.write_text(mutated, encoding="utf-8")
                    if arm == "repaired":
                        failed = subprocess.run(c["cmd"], cwd=c["cwd"], capture_output=True, text=True, timeout=60)
                        assert failed.returncode != 0 and c["diagnostic"][0] in failed.stderr, failed
                        path.write_text(clean, encoding="utf-8")
                run, result = watch(c["cmd"], c["cwd"], meter, root / "stats")
                if arm == "wrong-argument":
                    code, line = c["diagnostic"]
                    assert run.returncode != 0 and code in run.stderr, run
                    assert re.search(rf"{re.escape(path.name)}:{line}:\d+", run.stderr), run
                else:
                    assert run.returncode == 0, run
                if arm in ("source-edit", "wrong-argument"):
                    path.write_text(clean, encoding="utf-8")
                results[lang][arm].append(result)
        return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--cargo", default="cargo")
    parser.add_argument("--toolchain", default="1.87.0")
    parser.add_argument("--pairs", type=int, default=7)
    args = parser.parse_args()
    cargo = shutil.which(args.cargo)
    if sys.platform != "linux" or not cargo or args.pairs < 1:
        parser.error("Linux, cargo and a positive pair count are required")
    samples = edit_suite(args.bvm.resolve(strict=True), cargo, args.toolchain, args.pairs)
    medians = {lang: {arm: {k: statistics.median(v[k] for v in obs) for k in ("wall_ms", "peak_rss_kib")}
                      for arm, obs in arms.items()} for lang, arms in samples.items()}
    print(json.dumps({"pairs": args.pairs, "medians": medians, "samples": samples}, indent=2))
