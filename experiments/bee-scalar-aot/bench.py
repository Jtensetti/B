"""Time only the AOT and Rust classification kernels with a shared driver."""
import argparse
import os
from pathlib import Path
import platform
import random
import statistics
import struct
import subprocess
import sys
import tempfile

from check import ROOT, boundary_cases, call, compile_function


def compare(bvm, rustc, pairs):
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="bee-kernel-bench-") as directory:
        root = Path(directory)
        compile_function(bvm, ROOT / "subtitle-maintenance/rev2.bee", "classify", root)
        rust_obj = root / "rust.o"
        subprocess.run([*rustc, "--edition=2021", "--crate-type=lib", "--emit=obj",
                        "-C", "panic=abort", "-C", "opt-level=3",
                        "-C", "relocation-model=pic", here / "kernel.rs", "-o", rust_obj], check=True)
        rust_lib = root / "rust.so"
        subprocess.run(["cc", "-shared", "-nostdlib", "-Wl,--no-undefined",
                        rust_obj, "-o", rust_lib], check=True)
        rust = call(rust_lib)
        cases = list(boundary_cases(2))
        for args, expected in cases:
            assert rust(args) == expected, args
        binaries = {}
        for arm, kernel in (("bee", root / "program.S"), ("rust", rust_obj)):
            binaries[arm] = root / arm
            subprocess.run(["cc", "-O3", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            here / "kernel.c", kernel, "-o", binaries[arm]], check=True)
        rows = (cases * 5)[:25000]
        payload = b"".join(struct.pack("<6q", *row) for row, _ in rows)
        expected_sum = 160 * sum(ord(issue[0]) * 19 + len(issue) for _, issue in rows)
        intervals = {key: [] for key in binaries}
        rng = random.Random(1729)
        for _ in range(pairs):
            order = list(binaries)
            rng.shuffle(order)
            for key in order:
                output = subprocess.check_output([binaries[key]], input=payload, cwd=root,
                                                 env={"PATH": "", "HOME": os.fspath(root)}, timeout=10)
                checksum, ms = output.split()
                assert int(checksum) == expected_sum
                intervals[key].append(float(ms))
        return {key: statistics.median(measurements) for key, measurements in intervals.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--rust-toolchain", default="1.87.0")
    parser.add_argument("--pairs", type=int, default=13)
    args = parser.parse_args()
    if sys.platform != "linux" or platform.machine() != "x86_64" or args.pairs < 1:
        parser.error("Linux x86-64 and at least one pair are required")
    result = compare(args.bvm.resolve(strict=True), ["rustc", "+" + args.rust_toolchain], args.pairs)
    print("4,000,000 kernel calls per round, same C driver. Median ms:", result)
