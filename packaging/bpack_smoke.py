"""Build and relocate two .hive deliveries, removing their source and local providers."""
import argparse
from contextlib import contextmanager
import platform
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import sleep


ROOT = Path(__file__).resolve().parents[1]
MIXED = """use py:legacy_tariff as tariffs
foreign tariffs.price(Int) -> Int
use js:semver as versions
print tariffs.price(7)
print versions.satisfies("1.2.3", "^1.0.0")
print versions.satisfies("2.0.0", "^1.0.0")
"""
EXPECTED = ["21", "True", "False"]


def check_output(command, expected, **kwargs):
    output = subprocess.check_output(command, text=True, **kwargs)
    if output.splitlines() != expected:
        raise AssertionError(f"{command}: expected {expected!r}, got {output!r}")


def clear_replay_cache(cache: Path) -> None:
    # On Windows a recently used bundled executable can briefly deny deletion.
    # A cold replay still requires deletion; never swallow other or lasting errors.
    delays = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2)
    for delay in delays:
        try:
            shutil.rmtree(cache)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) != 32:  # ERROR_SHARING_VIOLATION
                raise
            sleep(delay)
    shutil.rmtree(cache)


@contextmanager
def replay_directory():
    target = Path(tempfile.mkdtemp(prefix="bpack-target-"))
    try:
        yield target
    finally:
        # The final cold replay can briefly leave node.exe locked again.
        clear_replay_cache(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("delivery", type=Path)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--pure-only", action="store_true")
    args = parser.parse_args()
    delivery = args.delivery.resolve()
    delivery.mkdir(parents=True, exist_ok=False)
    engine = shutil.copy2(args.engine, delivery)
    # Published files from the original measurement runs pin both formats.
    for archive in ("zip-v1.bpack", "compact-v1.bpack"):
        saved = ROOT / "tests/native_fixtures/bpack" / archive
        subprocess.run([engine, "verify", saved], check=True)
        check_output([engine, "run", saved], ["42"])
    env = {**os.environ, "BVM": str(engine)}
    cli = [sys.executable, "-m", "b_lang.cli"]
    with tempfile.TemporaryDirectory(prefix="bpack-build-") as folder:
        project = Path(folder)
        pure = project / "scale.bee"
        shutil.copyfile(ROOT / "tests/native_fixtures/scale.bee", pure)
        subprocess.run([*cli, "build", pure, "--edition", "0.20.1", "--target", "hive",
                        "-o", delivery / "pure.hive"], check=True, env=env)
        if not args.pure_only:
            fixture = ROOT / "experiments/node-interop"
            shutil.copytree(fixture / "node_modules", project / "node_modules")
            for name in ("package.json", "package-lock.json"):
                shutil.copyfile(fixture / name, project / name)
            source = project / "client.bee"
            source.write_text(MIXED, encoding="utf-8")
            (project / "legacy_tariff.py").write_text(
                "def price(n: int) -> int:\n    return 3 * n\n", encoding="utf-8")
            check_output([*cli, "run", source], EXPECTED, env=env)
            subprocess.run([*cli, "build", source, "--target", "hive", "-o", delivery / "mixed.hive"],
                           check=True, env=env)
    # None of the input files, project modules, or original node_modules exist now.
    with replay_directory() as target:
        (target / "legacy_tariff.py").write_text("raise RuntimeError('wrong provider')\n", encoding="utf-8")
        fake = target / "node_modules/semver"
        fake.mkdir(parents=True)
        (fake / "index.js").write_text("throw new Error('wrong provider')\n", encoding="utf-8")
        isolated = {**env, "PATH": str(target / "no-system-tools"), "BPACK_CACHE": str(target / "cache"),
                    "PYTHONPATH": str(target), "NODE_PATH": str(target / "node_modules")}
        check_output([engine, "run", delivery / "pure.hive"], ["2.0"], cwd=target, env=isolated)
        if not args.pure_only:
            package = delivery / "mixed.hive"
            abi_arch = {"x86_64": "amd64", "amd64": "amd64", "x64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
            expected_abi = f"A compatible {platform.system().lower()}/{abi_arch[platform.machine().lower()]} system ABI"
            subprocess.run([engine, "verify", "--allow-requirement", expected_abi, package],
                           check=True, cwd=target, env=isolated)
            for _ in range(2):
                check_output([engine, "run", package], EXPECTED, cwd=target, env=isolated)
            clear_replay_cache(target / "cache")
            check_output([engine, "run", package], EXPECTED, cwd=target, env=isolated)


if __name__ == "__main__":
    main()
