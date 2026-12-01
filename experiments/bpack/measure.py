"""Measure .bpack against exactly the same archived implementation on Linux."""

import argparse
import concurrent.futures
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import selectors
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
COUNT = 5_000_000
Q, R = divmod(COUNT, 97)
RESULT = str(8 * (Q * 96 * 97 // 2 + R * (R - 1) // 2))
ORACLES = {
    "calc": "42",
    "numpy_dot": str(4096 * sum(i * i for i in range(1024))),
    "dynamic": RESULT,
}


def digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reconstruct(archive, direct, vm):
    """Independent control extraction, used only with this study's own trusted archives."""
    with archive.open("rb") as stream:
        head = stream.read(4)
        magic = b"BPB1" if head == b"BPB1" else head[:2]
        if magic in (b"BPB1", b"B2"):
            stream.seek(len(magic))
            expected = stream.read(32 if magic == b"BPB1" else 4)
            compressed = stream.read()
            decoder = zlib.decompressobj(wbits=-15)
            raw = decoder.decompress(compressed) + decoder.flush()
            check = (hashlib.sha256(compressed).digest() if magic == b"BPB1"
                     else zlib.crc32(compressed).to_bytes(4, "little"))
            if not decoder.eof or decoder.unused_data or check != expected:
                raise ValueError("invalid compact pure BIR payload")
            direct.mkdir()
            bir = direct / "program.bir"
            bir.write_bytes(raw)
            overhead = (archive.stat().st_size - len(compressed)) / len(compressed)
            return [str(vm), "run", str(bir)], {
                "format": "BPB1" if magic == b"BPB1" else "B2",
                "bytes": archive.stat().st_size,
                "compressed_blob_bytes": len(compressed),
                "sha256": digest_file(archive),
                "overhead_fraction": overhead,
                "format_budget_pass": overhead <= 0.05,
            }
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read("bpack.json"))
        (target,) = manifest["targets"]
        for file in target["files"]:
            path = direct / file["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open("blobs/" + file["sha256"]) as src, path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if path.stat().st_size != file["size"] or digest_file(path) != file["sha256"]:
                raise ValueError(f"baseline disagrees with archive: {path}")
            if file["executable"]:
                path.chmod(0o755)
        payload = sum(
            i.compress_size
            for i in z.infolist()
            if i.filename.startswith("blobs/") and not i.is_dir()
        )
    entry = target["entry"]
    if entry == "@bir":
        command = [str(vm), "run", str(direct / target["args"][0])]
    else:
        command = [str(direct / entry)]
        command.extend(
            str(direct / a[6:]) if a.startswith("@file:") else a for a in target.get("args", [])
        )
    space = {
        "bytes": archive.stat().st_size,
        "compressed_blob_bytes": payload,
        "sha256": digest_file(archive),
    }
    space["overhead_fraction"] = (space["bytes"] - payload) / payload
    space["format_budget_pass"] = space["overhead_fraction"] <= 0.05
    return command, space


def rss_tree(pid):
    total = 0
    pending = {pid}
    seen = set()
    while pending:
        proc = pending.pop()
        if proc in seen:
            continue
        seen.add(proc)
        try:
            pages = int(Path(f"/proc/{proc}/statm").read_text().split()[1])
            total += pages * os.sysconf("SC_PAGE_SIZE") // 1024
            for thread in Path(f"/proc/{proc}/task").iterdir():
                pending.update(map(int, (thread / "children").read_text().split()))
        except (OSError, ValueError, IndexError):
            pass
    return total or None


def measure(cmd, cwd, env, name):
    def line(proc):
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            if not sel.select(90):
                raise TimeoutError("no response in 90 s")
        return proc.stdout.readline().decode().strip()

    with tempfile.TemporaryFile() as err:
        started = time.monotonic_ns()
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
            cwd=cwd,
            env=env,
            start_new_session=True,
            bufsize=0,
        )
        stopped = threading.Event()
        peak = None

        def sample():
            nonlocal peak
            while not stopped.is_set():
                obs = rss_tree(proc.pid)
                if obs:
                    peak = max(peak or 0, obs)
                stopped.wait(0.002)

        thread = threading.Thread(target=sample)
        thread.start()
        report = {}
        try:
            initial = line(proc)
            report["startup_ms"] = (time.monotonic_ns() - started) / 1e6
            output = initial
            if name == "dynamic":
                if initial != "bpack-ready":
                    raise RuntimeError(f"ready marker was {initial!r}")
                time.sleep(0.05)
                report["normal_rss_kib"] = rss_tree(proc.pid)
                begin = time.monotonic_ns()
                proc.stdin.write(b"compute\n")
                output = line(proc)
                report["steady_ms"] = (time.monotonic_ns() - begin) / 1e6
            proc.wait(timeout=20)
            report["total_ms"] = (time.monotonic_ns() - started) / 1e6
            report["output"] = output
            report["correct"] = (
                proc.returncode == 0 and output == ORACLES[name] and proc.stdout.read() == b""
            )
        except Exception as exc:
            report.update(correct=False, error=str(exc))
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            stopped.set()
            thread.join()
            proc.stdin.close()
            proc.stdout.close()
            report["peak_rss_kib"] = peak
        if not report["correct"]:
            err.seek(0)
            report["diagnostic"] = err.read()[-2000:].decode(errors="replace")
        return report


def summaries(rows):
    out = {}
    for mode in ("first", "warm"):
        result = {}
        for stat in ("startup_ms", "total_ms", "peak_rss_kib", "steady_ms", "normal_rss_kib"):
            values = {}
            for caller in ("direct", "pack"):
                obs = [
                    r[stat]
                    for r in rows
                    if r["mode"] == mode
                    and r["caller"] == caller
                    and r.get("correct")
                    and r.get(stat) is not None
                ]
                if len(obs) == 5:
                    values[caller] = statistics.median(obs)
            if len(values) != 2:
                continue
            d = values["direct"]
            if stat == "startup_ms":
                ceiling = d + (max(0.05 * d, 10) if mode == "warm" else max(0.10 * d, 100))
            elif stat == "steady_ms":
                ceiling = 1.01 * d
            elif stat.endswith("_kib"):
                ceiling = d + max(0.05 * d, 10240)
            else:
                ceiling = None
            if ceiling is not None:
                values.update(ceiling=ceiling, passed=values["pack"] <= ceiling)
            result[stat] = values
        out[mode] = result
    return out


def footprint(paths):
    inodes = set()
    logical = allocated = duplicates = 0
    for root in paths:
        for path in ([root] if root.is_file() else root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            stat = path.stat()
            key = (stat.st_dev, stat.st_ino)
            if key in inodes:
                duplicates += 1
                continue
            inodes.add(key)
            logical += stat.st_size
            allocated += stat.st_blocks * 512
    return dict(unique_bytes=logical, allocated_bytes=allocated, additional_hardlinks=duplicates)


def prepare(build, packs, vm, storage):
    src = build / "project"
    shutil.copytree(HERE / "fixtures", src)
    shutil.copy2(REPO / "experiments/large-library-workloads/numpy_dot.bee", src)
    for name in ORACLES:
        command = [
            sys.executable,
            "-m",
            "b_lang.cli",
            "build",
            str(src / (name + ".bee")),
            "--target",
            "bpack",
            "-o",
            str(build / (name + ".bpack")),
        ]
        command.extend(["--storage", storage])
        if name == "dynamic":
            command.extend(["--include-python", "bpack_plugin"])
        subprocess.run(command, cwd=REPO, check=True, env={**os.environ, "BVM": str(vm)})
        shutil.move(build / (name + ".bpack"), packs)
    shutil.rmtree(src)


def clean_chroot(archive, vm, name, cwd):
    # The kernel sees a fresh network namespace, a private mount namespace and
    # a filesystem with only the B launcher, the test package and base OS libs.
    root = cwd / ("jail-" + name)
    root.mkdir()
    script = HERE / "offline.sh"
    inp = b"compute\n" if name == "dynamic" else b""
    ans = subprocess.run(
        ["unshare", "-Urnmpf", "sh", str(script), str(root), str(archive), str(vm)],
        capture_output=True,
        input=inp,
        timeout=120,
    )
    output = ans.stdout.decode(errors="replace").splitlines()
    expected = (["bpack-ready"] if name == "dynamic" else []) + [ORACLES[name]]
    return {
        "ok": ans.returncode == 0 and output == expected,
        "exit": ans.returncode,
        "stdout": output,
        "diagnostic": ans.stderr.decode(errors="replace")[-2000:],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--storage", choices=("compact", "fast-start"), default="compact")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True, help="empty study directory")
    parser.add_argument(
        "--packages", type=Path, help="directory with prepared archives (skips sealing)"
    )
    parser.add_argument("--emulator", type=Path)
    parser.add_argument("--emulated-engine", type=Path)
    args = parser.parse_args()
    vm = args.engine.resolve()
    study = args.workspace.resolve()
    study.mkdir(parents=True, exist_ok=False)
    packs = study / "packages"
    packs.mkdir()
    if args.packages:
        for name in ORACLES:
            shutil.copyfile(args.packages / (name + ".bpack"), packs / (name + ".bpack"))
    else:
        build = study / "seal"
        build.mkdir()
        prepare(build, packs, vm, args.storage)
    cwd = study / "client"
    cwd.mkdir()
    (cwd / "bpack_plugin.py").write_text("raise RuntimeError('unexpected environment plugin')\n")
    env = {
        "HOME": str(cwd),
        "PATH": str(cwd / "missing-hosts"),
        "LANG": "C.UTF-8",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    report = {
        "storage": args.storage if not args.packages else "provided",
        "revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "engine_sha256": digest_file(vm),
        "protocol_sha256": digest_file(HERE / "PROTOCOL.md"),
        "platform": platform.platform(),
        "cpu": next(
            (
                l.split(":")[-1].strip()
                for l in Path("/proc/cpuinfo").read_text().splitlines()
                if l.startswith("model name")
            ),
            None,
        ),
        "python": sys.version,
        "numpy": version("numpy"),
        "pyinstaller": version("pyinstaller"),
        "engine_go": subprocess.check_output(["go", "version", str(vm)], text=True).strip(),
        "emulator_version": (
            subprocess.check_output([str(args.emulator), "--version"], text=True).splitlines()[0]
            if args.emulator
            else None
        ),
        "workloads": {},
    }

    def save():
        args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")

    direct_commands = {}
    for name in ORACLES:
        pack = packs / (name + ".bpack")
        direct = study / ("direct-" + name)
        cmd, space = reconstruct(pack, direct, vm)
        direct_commands[name] = cmd
        collection = {"archive": space, "runs": []}
        report["workloads"][name] = collection
        packaged = [str(vm), "run", str(pack)]
        warm = study / ("warm-" + name)
        for mode in ("first", "warm"):
            if mode == "warm":
                warmup = measure(packaged, cwd, {**env, "BPACK_CACHE": str(warm)}, name)
                collection["warmup_correct"] = warmup["correct"]
            for i in range(5):
                cache = warm if mode == "warm" else study / ("first-" + name + str(i))
                for caller in (("direct", "pack") if i % 2 == 0 else ("pack", "direct")):
                    command = cmd if caller == "direct" else packaged
                    item_env = {**env, "BPACK_CACHE": str(cache)}
                    if caller == "direct":
                        item_env["BPACK_ROOT"] = str(direct)
                    obs = measure(command, cwd, item_env, name)
                    collection["runs"].append(
                        {"mode": mode, "caller": caller, "pair": i + 1, **obs}
                    )
                if mode == "first" and cache.exists():
                    shutil.rmtree(cache)
                save()
        collection["comparisons"] = summaries(collection["runs"])
        collection["offline"] = clean_chroot(pack, vm, name, study)
        collection["warm_cache_and_archive"] = footprint([pack, warm])
        save()
    shared = study / "shared"
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        jobs = {
            n: pool.submit(
                measure,
                [str(vm), "run", str(packs / (n + ".bpack"))],
                cwd,
                {**env, "BPACK_CACHE": str(shared)},
                n,
            )
            for n in ("numpy_dot", "dynamic")
        }
        report["concurrent"] = {n: job.result() for n, job in jobs.items()}
    # Verify shared payloads by inode in both target views. A cache can contain
    # a single object name even when racing processes kept private copies.
    save()
    target_paths = [p for p in (shared / "targets").iterdir() if p.is_dir()]
    if len(target_paths) != 2:
        raise ValueError(f"expected two target views, found {len(target_paths)}")
    views = []
    for target in target_paths:
        files = {}
        for path in target.rglob("*"):
            if path.is_file() and not path.is_symlink():
                stat = path.stat()
                key = (digest_file(path), stat.st_mode & 0o111 != 0)
                files.setdefault(key, set()).add((stat.st_dev, stat.st_ino))
        views.append(files)
    common = views[0].keys() & views[1].keys()
    shared_files = sum(views[0][key] == views[1][key] and len(views[0][key]) == 1 for key in common)
    report["sharing"] = {
        "shared_cache": footprint([shared]),
        "separate_caches": footprint([study / "warm-numpy_dot", study / "warm-dynamic"]),
        "common_payloads": len(common),
        "common_payloads_sharing_one_inode": shared_files,
        "passed": bool(common) and len(common) == shared_files,
    }
    if args.emulator and args.emulated_engine:
        arm = [str(args.emulator.resolve()), str(args.emulated_engine.resolve())]
        report["emulated_pure"] = {
            name: measure(command, cwd, {**env, "BPACK_CACHE": str(study / "arm-cache")}, "calc")
            for name, command in (
                ("pack", arm + ["run", str(packs / "calc.bpack")]),
                ("direct", arm + direct_commands["calc"][1:]),
            )
        }
        for name in ("numpy_dot", "dynamic"):
            p = subprocess.run(
                [*arm, "run", str(packs / (name + ".bpack"))],
                env=env,
                capture_output=True,
                timeout=60,
            )
            report.setdefault("foreign_platform", {})[name] = {
                "exit": p.returncode,
                "stderr": p.stderr.decode()[-1500:],
            }
    else:
        report["emulated_pure"] = {"status": "unavailable"}
    checks = [
        {"case": name, "mode": mode, "metric": metric, "passed": value["passed"]}
        for name, case in report["workloads"].items()
        for mode, metrics in case["comparisons"].items()
        for metric, value in metrics.items()
        if "passed" in value
    ]
    for name, case in report["workloads"].items():
        checks.append(
            {
                "case": name,
                "metric": "format_overhead",
                "passed": case["archive"]["format_budget_pass"],
            }
        )
        for mode in ("first", "warm"):
            required = {"startup_ms", "peak_rss_kib"}
            if name == "dynamic":
                required.update({"normal_rss_kib", "steady_ms"})
            absent = required - set(case["comparisons"][mode])
            checks.extend(
                {
                    "case": name,
                    "mode": mode,
                    "metric": metric,
                    "passed": False,
                    "status": "incomplete",
                }
                for metric in sorted(absent)
            )
    report["gates"] = checks
    report["all_resource_budgets_pass"] = all(c["passed"] for c in checks)
    save()
    return int(
        not report["all_resource_budgets_pass"]
        or not report["sharing"]["passed"]
        or any(not row["correct"] for c in report["workloads"].values() for row in c["runs"])
        or any(not c["offline"]["ok"] for c in report["workloads"].values())
        or any(not x["correct"] for x in report["concurrent"].values())
        or any(not case["warmup_correct"] for case in report["workloads"].values())
        or any(
            not obs.get("correct", True)
            for obs in report["emulated_pure"].values()
            if isinstance(obs, dict)
        )
        or any(
            obs["exit"] == 0 or "no bpack target" not in obs["stderr"]
            for obs in report.get("foreign_platform", {}).values()
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
