"""CRC-32 end to end: the same pinned Rust crate in Bee and a direct Rust CLI."""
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
import zlib


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SEED = 33
CALLS = 32


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, timeout=180, **kwargs)


def project(output):
    with tempfile.TemporaryDirectory(prefix="bee-rust-crc-", dir=output.parent) as temp:
        work = Path(temp)
        for name in ("Cargo.toml", "Cargo.lock"):
            shutil.copyfile(HERE / name, work / name)
        shutil.copytree(HERE / "src", work / "src")
        env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(work / "bee-cache"),
               "CARGO_TARGET_DIR": str(work / "target")}
        env.pop("BVM", None)
        cargo = ["cargo", "build", "--release", "--offline", "--locked"]
        run(cargo, cwd=work, env=env)
        metadata = json.loads(run(["cargo", "metadata", "--offline", "--locked", "--format-version", "1"],
                                  capture_output=True, cwd=work, env=env).stdout)
        notices = []
        for package in metadata["packages"]:
            if package["source"] is None:
                continue
            folder = Path(package["manifest_path"]).parent
            files = sorted(folder.glob("LICENSE*"))
            if not files:
                raise RuntimeError(f"No license shipped by {package['name']}")
            notices.extend(f"{package['name']} {package['version']} · {p.name}\n{p.read_text(encoding='utf-8')}"
                           for p in files)
        sysroot = Path(run(["rustc", "--print", "sysroot"], capture_output=True, cwd=work, env=env,
                           text=True).stdout.strip())
        rust_notice = sysroot / "share" / "doc" / "rust" / "COPYRIGHT-library.html"
        notices.append(f"Rust standard library notices\n{rust_notice.read_text(encoding='utf-8')}")
        gcc = Path(run(["cc", "-print-file-name=libgcc_s.so.1"], capture_output=True, env=env,
                       text=True).stdout.strip()).resolve(strict=True)
        shutil.copyfile(gcc, work / "libgcc_s.so.1")
        shutil.copyfile("/usr/share/doc/libgcc-s1/copyright", work / "GCC-LICENSE.txt")
        (work / "LICENSES.txt").write_text("\n\n".join(notices), encoding="utf-8")
        built = work / "target" / "release"
        (work / "provider.json").write_text(json.dumps({
            "library": "libbee_crc_fixture.so", "license": "LICENSES.txt",
            "dependencies": [{"library": "libgcc_s.so.1", "license": "GCC-LICENSE.txt"}],
            "functions": [
                {"name": "checksum", "symbol": "bee_rust_crc32", "type": "u64_text", "arity": 2},
                {"name": "process_id", "symbol": "bee_rust_pid", "type": "u64", "arity": 0},
            ],
        }), encoding="utf-8")
        provider = built / "libbee_crc_fixture.so"
        shutil.copyfile(provider, work / provider.name)
        call = f"crc.checksum({SEED}, payload)"
        (work / "app.bee").write_text('let payload = read_input()\n' + f'print {call}\n' * CALLS,
                                      encoding="utf-8")
        (work / "pid.bee").write_text("print crc.process_id()\n", encoding="utf-8")
        cases = ("123456789", "", 'Bee 🍯\0"')
        (work / "examples.bee").write_text("".join(
            f"example crc.checksum({SEED}, {json.dumps(value, ensure_ascii=False)}) "
            f"== {zlib.crc32(value.encode('utf-8'), SEED)}\n" for value in cases
        ), encoding="utf-8")

        def cli(*args, **kwargs):
            return subprocess.run([sys.executable, "-m", "b_lang.cli", *args,
                                   "--native-provider", "crc=provider.json"],
                                  cwd=work, env=env, timeout=180, **kwargs)

        assert cli("check", "app.bee", "--native-examples", "examples.bee").returncode == 0
        flags = ("--target", "hive", "--self-contained")
        assert cli("build", "app.bee", *flags, "--native-examples", "examples.bee",
                   "-o", output / "bee").returncode == 0
        assert cli("build", "pid.bee", *flags, "-o", output / "pid").returncode == 0
        shutil.copy2(built / "bee-crc-fixture", output / "rust")
        shutil.copy2(work / "LICENSES.txt", output / "RUST-NOTICES.txt")
        (work / "examples.bee").unlink()
        old = hashlib.sha256((output / "bee").read_bytes()).digest()
        run([*cargo, "--features", "wrong"], cwd=work, env=env)
        shutil.copyfile(provider, work / provider.name)
        rejected = cli("build", "app.bee", *flags, "--native-baseline", output / "bee",
                       "-o", output / "wrong", capture_output=True, text=True)
        assert rejected.returncode and "E_LIBRARY_BEHAVIOR" in rejected.stderr, rejected.stderr
        assert not (output / "wrong").exists()
        assert old == hashlib.sha256((output / "bee").read_bytes()).digest()
    # The source checkout containing provider binary, Cargo targets and examples
    # no longer exists when the two independent deliveries are started.


def replay(output, pairs):
    with tempfile.TemporaryDirectory(prefix="bee-rust-recipient-") as directory:
        root = Path(directory)

        def env(cache):
            return {"PATH": "", "HOME": str(root), "BPACK_CACHE": str(root / cache)}

        with subprocess.Popen([output / "pid"], env=env("pid"), cwd=root,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                stdout, stderr = proc.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise
            assert (proc.returncode, stdout, stderr) == (0, f"{proc.pid}\n".encode(), b"")

        def compare(arm, payload, expected, cache):
            start = perf_counter_ns()
            result = run([output / arm], input=payload, env=env(cache), cwd=root, capture_output=True)
            elapsed = (perf_counter_ns() - start) / 1e6
            assert (result.stdout, result.stderr) == (expected, b""), result
            return elapsed

        def expected(data):
            return f"{zlib.crc32(data, SEED)}\n".encode() * CALLS

        for payload in (b"123456789", b"", 'Bee 🍯\0"'.encode()):
            for arm in ("bee", "rust"):
                compare(arm, payload, expected(payload), "small")

        unit = "Bee 🍯\0".encode()
        count, padding = divmod(1024 * 1024, len(unit))
        big = unit * count + b"x" * padding
        gold = expected(big)
        rng = random.Random(20261204)
        samples = []
        for i in range(pairs):
            order = ["bee", "rust"]
            rng.shuffle(order)
            samples.append({arm: compare(arm, big, gold, f"pair-{i}") for arm in order})
        return {
            "bytes": {arm: (output / arm).stat().st_size for arm in ("bee", "rust")},
            "one_mib_32_calls": {
                "paired_completion_ms": samples,
                "median_ms": {arm: statistics.median(row[arm] for row in samples)
                              for arm in ("bee", "rust")},
            },
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", type=int, default=7)
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be at least one")
    output = args.output.resolve()
    output.mkdir()
    project(output)
    print(json.dumps(replay(output, args.pairs), indent=2))
