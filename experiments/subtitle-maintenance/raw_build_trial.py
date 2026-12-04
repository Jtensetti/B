"""Time application-only check and build, using installed tools and cached Rust dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

from raw_vtt_trial import HERE, generated, want, load_policy


def watch(command, cwd, meter, stat):
    stat.unlink(missing_ok=True)
    run = subprocess.run([meter, stat, *command], cwd=cwd, capture_output=True, text=True, timeout=180)
    if not stat.is_file():
        raise RuntimeError(f"compile measurement did not finish: {run}")
    wall, rss = stat.read_text().split()
    return run, {"wall_ms": float(wall), "peak_rss_kib": int(rss)}


def compile_suite(bvm, cargo, toolchain, pairs):
    with tempfile.TemporaryDirectory(prefix="bee-raw-build-") as work:
        root = Path(work)
        meter = root / "meter"
        subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", HERE / "resource_meter.c",
                        "-o", meter], check=True, timeout=30)
        bee = root / "bee"
        bee.mkdir()
        for name in ("raw-vtt-audit.bee", "vtt_profile.bee", "rev2.bee"):
            shutil.copyfile(HERE / name, bee / name)
        rust = root / "rust"
        shutil.copytree(HERE / "native-baseline", rust, ignore=shutil.ignore_patterns("target"))
        target = root / "rust-target"
        bee_file = bee / "raw-vtt-audit.bee"
        rust_file = rust / "src/bin/raw_vtt.rs"
        bee_good = bee_file.read_text(encoding="utf-8")
        rust_good = rust_file.read_text(encoding="utf-8")
        bee_old = 'assert vtt.header_ok(lines[0] ?? "")'
        rust_old = 'let result = audit(parse(&input)?)?;'
        assert bee_good.count(bee_old) == rust_good.count(rust_old) == 1
        bee_line = bee_good[:bee_good.index(bee_old)].count("\n") + 1
        rust_line = rust_good[:rust_good.index(rust_old)].count("\n") + 1
        bee_bad = bee_good.replace(bee_old, 'assert vtt.header_ok(42)')
        rust_bad = rust_good.replace(rust_old, 'let _ = millis(42); ' + rust_old)
        cargo_base = [cargo, "+" + toolchain]
        opts = ["--release", "--offline", "--target-dir", target]
        def rust_cmd(action):
            return [*cargo_base, action, "--quiet", "--locked", *opts, "--bin", "raw_vtt"]

        # Build dependencies once, outside measurement. Do not retain an app artifact.
        subprocess.run(rust_cmd("check"), cwd=rust, check=True, timeout=180)
        subprocess.run(rust_cmd("build"), cwd=rust, check=True, timeout=180)
        dep_names = {p.name for p in (target / "release/deps").glob("libserde_json-*")}
        assert dep_names, "missing warmed dependencies"
        def clean_rust():
            subprocess.run([*cargo_base, "clean", "--quiet", *opts, "-p", "subtitle-audit-reference"],
                           cwd=rust, check=True, timeout=60)
            assert dep_names <= {p.name for p in (target / "release/deps").glob("libserde_json-*")}
            assert not (target / "release/raw_vtt").exists(), "old app executable survived cleaning"

        def bee_cmd(action, *extra):
            return [bvm, action, bee_file, "--edition", "0.38", *extra]

        cases = {
            "bee-check": (bee_cmd("check"), bee, False),
            "rust-check": (rust_cmd("check"), rust, False),
            "bee-type-error": (bee_cmd("check"), bee, True),
            "rust-type-error": (rust_cmd("check"), rust, True),
            "bee-standalone-build": (bee_cmd("build", "--target", "native", "-o", root / "audit"), bee, False),
            "bee-hive-build": (bee_cmd("build", "--target", "hive", "-o", root / "audit.hive"), bee, False),
            "rust-machine-code-build": (rust_cmd("build"), rust, False),
        }
        samples = {name: [] for name in cases}
        rng = random.Random(20261204)
        errors = {}
        for round_id in range(pairs):
            order = list(cases)
            rng.shuffle(order)
            for name in order:
                command, cwd, rejected = cases[name]
                src = bee_file if cwd == bee else rust_file
                valid = bee_good if cwd == bee else rust_good
                invalid = bee_bad if cwd == bee else rust_bad
                src.write_text(invalid if rejected else valid, encoding="utf-8")
                if cwd == rust:
                    clean_rust()
                if name == "bee-standalone-build":
                    (root / "audit").unlink(missing_ok=True)
                if name == "bee-hive-build":
                    (root / "audit.hive").unlink(missing_ok=True)
                result, stats = watch(command, cwd, meter, root / "stats")
                if rejected:
                    line = bee_line if cwd == bee else rust_line
                    kind = "E_TYPE" if cwd == bee else "E0308"
                    assert result.returncode != 0 and kind in result.stderr, result
                    assert re.search(rf"{re.escape(src.name)}:{line}:\d+", result.stderr), result
                    errors[name] = {"code": kind, "line": line}
                else:
                    assert result.returncode == 0, result
                samples[name].append(stats)

        # Verify that both builds actually produce the same deployed program behavior.
        # These final builds and replays are not part of the compilation measurements.
        bee_file.write_text(bee_good, encoding="utf-8")
        rust_file.write_text(rust_good, encoding="utf-8")
        for key in ("bee-standalone-build", "bee-hive-build", "rust-machine-code-build"):
            command, cwd, _ = cases[key]
            subprocess.run(command, cwd=cwd, check=True, timeout=180)
        delivery = {"bee": [root / "audit"], "hive": [bvm, "run", root / "audit.hive"],
                    "rust": [target / "release/raw_vtt"]}
        paths = {arm: cmd[-1] for arm, cmd in delivery.items()}
        shutil.rmtree(bee)
        shutil.rmtree(rust)
        policy = load_policy("python", 2)
        for data in ((HERE / "lecture.vtt").read_bytes(), generated(262).encode()):
            expected = want(data, policy)
            for cmd in delivery.values():
                done = subprocess.run(cmd, input=data, capture_output=True, timeout=10,
                                      cwd=root, env={"PATH": "", "HOME": work, "BPACK_CACHE": str(root / "cache")})
                assert done.returncode == 0 and not done.stderr and json.loads(done.stdout) == expected, done
        return {"pairs": pairs, "rust_toolchain": toolchain,
                "bee_compiler_sha256": hashlib.sha256(Path(bvm).read_bytes()).hexdigest(),
                "diagnostics": errors, "samples": samples,
                "size_bytes": {arm: path.stat().st_size for arm, path in paths.items()},
                "medians": {key: {metric: statistics.median(s[metric] for s in vals)
                                  for metric in ("wall_ms", "peak_rss_kib")} for key, vals in samples.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--cargo", default="cargo")
    parser.add_argument("--toolchain", default="1.87.0")
    parser.add_argument("--pairs", type=int, default=7)
    args = parser.parse_args()
    if sys.platform != "linux" or args.pairs < 1:
        parser.error("Linux is required and --pairs must be positive")
    cargo = shutil.which(args.cargo)
    if not cargo:
        parser.error("cargo is required")
    print(json.dumps(compile_suite(args.bvm.resolve(strict=True), cargo, args.toolchain, args.pairs), indent=2))
