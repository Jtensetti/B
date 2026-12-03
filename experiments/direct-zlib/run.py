"""One fixed direct call, with the same shared object in Bee and C."""
import argparse
import ctypes
import errno
import json
import os
from pathlib import Path
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import zlib

ROOT = Path(__file__).resolve().parents[2]
VM = ROOT / "b_lang/nativevm"
FIXTURE = Path(__file__).resolve().parent
ABI = "A compatible linux/amd64 system ABI"
REPEATS = 120


def deny_network():
    # Test isolation only; this is not a general-purpose sandbox.
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = lib.seccomp_release.argtypes = [ctypes.c_void_p]
    ctx = lib.seccomp_init(0x7fff0000)
    if not ctx:
        raise RuntimeError("could not initialize network filter")
    for name in (b"socket", b"connect", b"io_uring_setup"):
        nr = lib.seccomp_syscall_resolve_name(name)
        if nr < 0 or lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
            raise RuntimeError(f"could not block {name}")
    if lib.seccomp_load(ctx):
        raise RuntimeError("could not load network filter")
    lib.seccomp_release(ctx)


def command(*args, **kw):
    return subprocess.run([str(x) for x in args], check=True, **kw)


def prepare(work, library, license_path):
    from b_lang.bpack import _archive

    bvm, regular = work / "bvm-experiment", work / "bvm"
    command("go", "build", "-buildvcs=false", "-tags=bee_experiment_zlib", "-o", bvm, ".",
            cwd=VM, env={**os.environ, "CGO_ENABLED": "1"})
    command("go", "build", "-buildvcs=false", "-o", regular, ".", cwd=VM,
            env={**os.environ, "CGO_ENABLED": "0"})
    provider, client = work / "provider.bee", work / "client.bee"
    provider.write_text("fn crc(data: Text) -> Int pure = 0\n")
    client.write_text("let data = next_line()\nprint zlib.crc(data)\n")
    comb = work / "zlib.comb"
    command(bvm, "build", provider, "--edition", "0.38", "--target", "comb", "-o", comb)
    ir = json.loads(comb.read_text())
    ir["statements"][0]["expression"] = {
        "op": "core", "type": "Int", "value": "experiment_zlib_crc32",
        "operands": [{"op": "name", "type": "Text", "value": "data"}],
    }
    comb.write_text(json.dumps(ir))
    rejected = subprocess.run([regular, "check", comb], capture_output=True)
    assert rejected.returncode and b"unknown core operation" in rejected.stderr
    wrong = work / "wrong.bee"
    wrong.write_text("print zlib.crc(123)\n")
    flags = ["--edition", "0.38", "--library", f"zlib={comb}"]
    rejected = subprocess.run([bvm, "build", wrong, *flags, "-o", work / "bad"], capture_output=True)
    assert rejected.returncode and b"E_TYPE" in rejected.stderr
    stage = work / "stage"
    stage.mkdir()
    command(bvm, "build", client, *flags, "-o", stage / "bee-crc")
    client.write_text(f"let data = next_line()\nprint total([zlib.crc(data) for i in steps({REPEATS})])\n")
    command(bvm, "build", client, *flags, "-o", work / "bee-crc-repeat")
    shutil.copyfile(library, stage / "libz.so.1")
    shutil.copyfile(library, work / "libz.so.1")
    shutil.copyfile(license_path, stage / "LICENSE-zlib")
    archive = work / "native-zlib.hive"
    _archive(stage, archive, "0.38", {"os": "linux", "arch": "amd64", "entry": "bee-crc", "args": []}, [ABI])
    ref = work / "c-crc"
    command("cc", "-O3", "-Wall", "-Wextra", "-I", VM, FIXTURE / "reference.c", "-ldl", "-o", ref)
    return archive, regular, ref, stage


def measure(work, archive, bvm, ref, stage, runs):
    restore = work / "restored"
    restore.mkdir()
    backup = restore / "copied.hive"
    shutil.copyfile(archive, backup)
    baseline = work / "baseline"
    baseline.mkdir()
    shipped = baseline / "libz.so.1"
    shutil.copyfile(stage / shipped.name, shipped)
    direct = baseline / "bee-crc"
    shutil.copy2(stage / direct.name, direct)
    shutil.rmtree(stage)
    for name in ("provider.bee", "client.bee", "wrong.bee", "zlib.comb"):
        (work / name).unlink()
    env = {"PATH": str(restore / "no-tools"), "HOME": str(restore / "home"),
           "BPACK_CACHE": str(restore / "fresh-cache")}
    deny_network()
    try:
        socket.socket()
    except PermissionError:
        pass
    else:
        raise RuntimeError("network isolation did not apply")
    command(bvm, "verify", "--allow-requirement", ABI, backup, cwd=restore, env=env)
    # Negative test: an installed system zlib must not rescue a missing sibling copy.
    shipped.rename(shipped.with_suffix(".missing"))
    missing = subprocess.run([direct], input=b"123456789\n", capture_output=True, cwd=restore, env=env)
    assert missing.returncode and b"expected crc32_z" in missing.stderr
    shipped.with_suffix(".missing").rename(shipped)
    def run(argv, payload, environment=env):
        return command(*argv, input=payload + b"\n", capture_output=True, cwd=restore,
                       env=environment, timeout=30).stdout
    hive = [bvm, backup]
    gold = b"3421780262\n"  # Standard CRC-32 check value for 123456789.
    assert run(hive, b"123456789") == gold

    results = {}
    for size in (9, 1024 * 1024, 8 * 1024 * 1024):
        payload = (b"A Bee zlib workload. " * (size // 21 + 1))[:size]
        expected = f"{zlib.crc32(payload)}\n".encode()
        methods = {"c_direct": [ref, shipped], "bee_direct": [direct], "bee_hive_warm": hive}
        times = {key: [] for key in methods}
        for idx in range(runs):
            order = list(methods)
            for key in order[idx % 3:] + order[:idx % 3]:
                start = time.perf_counter_ns()
                output = run(methods[key], payload)
                times[key].append((time.perf_counter_ns() - start) / 1e6)
                assert output == expected
        results[size] = {key: round(statistics.median(values), 2) for key, values in times.items()}
    # Same 1 MiB read once, then reuse it for repeated calls in one process.
    size = 1024 * 1024
    payload = (b"A Bee zlib workload. " * (size // 21 + 1))[:size]
    expected = f"{zlib.crc32(payload) * REPEATS}\n".encode()
    calls = {"c_direct": [ref, shipped, str(REPEATS)], "bee_direct": [work / "bee-crc-repeat"]}
    totals = {key: [] for key in calls}
    for idx in range(runs):
        order = list(calls)
        for key in order[idx % 2:] + order[:idx % 2]:
            start = time.perf_counter_ns()
            output = run(calls[key], payload)
            totals[key].append((time.perf_counter_ns() - start) / 1e6)
            assert output == expected
    batched = {key: round(statistics.median(values), 2) for key, values in totals.items()}
    cold = []
    for idx in range(3):
        cold_env = {**env, "BPACK_CACHE": str(restore / f"cold-{idx}")}
        start = time.perf_counter_ns()
        assert run(hive, b"123456789", cold_env) == gold
        cold.append((time.perf_counter_ns() - start) / 1e6)
    return results, batched, round(statistics.median(cold), 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zlib", type=Path, required=True, help="trusted libz.so.1 from this Linux x86-64 ABI")
    parser.add_argument("--license", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="optional copy of the tested Hive")
    parser.add_argument("--runs", type=int, default=15)
    args = parser.parse_args()
    if sys.platform != "linux" or os.uname().machine != "x86_64" or args.runs < 1:
        parser.error("this experiment requires Linux x86-64 and at least one run")
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="bee-zlib-") as path:
        root = Path(path)
        archive, bvm, ref, stage = prepare(root, args.zlib.resolve(strict=True), args.license.resolve(strict=True))
        ms, batched, cold = measure(root, archive, bvm, ref, stage, args.runs)
        print(json.dumps({"median_ms": ms, "hive_bytes": archive.stat().st_size,
                          "runs_per_case": args.runs, "same_1_mib_reused": {"calls": REPEATS, "median_ms": batched},
                          "cold_hive_median_ms": cold, "fresh_restores": 3}, indent=2))
        if args.output:
            with args.output.open("xb") as dst, archive.open("rb") as src:
                shutil.copyfileobj(src, dst)


if __name__ == "__main__":
    main()
