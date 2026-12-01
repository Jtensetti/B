"""Sealed package series 2: seal, then measure preservation and budgets on one platform.

    python series.py seal --engine BVM --out DIR
    python series.py measure --engine BVM --packages DIR --workspace EMPTY --out FILE [--smoke]

Sealing runs in the Python that holds the libraries. Measuring runs in a different Python
with only psutil, after the sealing Python, Node and the Go, Rust and .NET toolchains have
been removed. --smoke runs each package once for correctness and reports no timings.
"""
import argparse
import hashlib
import json
import os
import platform
import queue
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FIXTURES = HERE / "fixtures"
ORACLES = {
    "pure": "143999352",
    "numpy": "23421899505664",
    "scipy": "167424176327",
    "pandas": "4999050045",
    "npm": "79734",
    "go": "71999998827",
    "rust": "71999998827",
    "dotnet": "71999998827",
    "dynamic": "1919991032",
}
READY = {name: ("bpack-ready" if name == "dynamic" else "ready") for name in ORACLES}
PAIRS = 7
WINDOWS = os.name == "nt"


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def machine():
    m = platform.machine().lower()
    return {"x86_64": "amd64", "amd64": "amd64", "x64": "amd64", "arm64": "arm64", "aarch64": "arm64"}[m]


def goos():
    return {"linux": "linux", "darwin": "darwin", "win32": "windows"}[sys.platform]


# ---------------------------------------------------------------- sealing

def seal(args):
    vm = args.engine.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="bpack-series2-") as tmp:
        project = Path(tmp) / "project"
        shutil.copytree(FIXTURES, project, ignore=shutil.ignore_patterns("node_modules", "__pycache__"))
        shutil.copytree(REPO / "experiments/node-interop/node_modules", project / "node_modules")
        env = {**os.environ, "BVM": str(vm), "B_CACHE_DIR": str(Path(tmp) / "b-cache"), "PYTHONUTF8": "1"}
        for name in ORACLES:
            command = [sys.executable, "-m", "b_lang.cli", "build", name + ".bee", "--target", "bpack",
                       "-o", str(out / (name + ".bpack"))]
            if name == "dynamic":
                command += ["--include-python", "bpack_plugin"]
            started = time.monotonic()
            subprocess.run(command, cwd=project, env={**env, "PYTHONPATH": str(REPO)}, check=True)
            print(f"sealed {name} in {time.monotonic() - started:.1f} s", flush=True)
    versions = {}
    for module in ("numpy", "scipy", "pandas", "PyInstaller"):
        try:
            versions[module] = __import__(module).__version__
        except ImportError:
            versions[module] = None
    for tool, cmd in {"node": ["node", "--version"], "go": ["go", "version"], "cargo": ["cargo", "--version"],
                      "dotnet": ["dotnet", "--version"]}.items():
        try:
            versions[tool] = subprocess.check_output(cmd, text=True).strip()
        except OSError:
            versions[tool] = None
    (out / "seal.json").write_text(json.dumps({
        "python": sys.version, "executable": sys.executable, "versions": versions,
        "packages": {n: digest(out / (n + ".bpack")) for n in ORACLES}}, indent=2) + "\n")


# ---------------------------------------------------------------- baseline payloads

def select_target(manifest):
    native = [t for t in manifest["targets"] if t["os"] == goos() and t["arch"] == machine()]
    portable = [t for t in manifest["targets"] if t["os"] == t["arch"] == "any" and t["entry"] == "@bir"]
    return (native or portable or [None])[0]


def reconstruct(archive, direct, vm):
    """The identical payload, laid out by this script, run without bvm's package path."""
    data = archive.read_bytes()
    direct.mkdir()
    if data[:2] == b"B2" or data[:4] == b"BPB1":
        legacy = data[:4] == b"BPB1"
        head = 36 if legacy else 6
        compressed = data[head:]
        check = hashlib.sha256(compressed).digest() if legacy else struct.pack("<I", zlib.crc32(compressed))
        decoder = zlib.decompressobj(wbits=-15)
        raw = decoder.decompress(compressed) + decoder.flush()
        if not decoder.eof or decoder.unused_data or check != data[head - len(check):head]:
            raise ValueError("invalid compact payload")
        (direct / "program.bir").write_bytes(raw)
        overhead = (len(data) - len(compressed)) / len(compressed)
        space = {"format": "BPB1" if legacy else "B2", "bytes": len(data), "payload_bytes": len(compressed)}
        target = {"os": "any", "arch": "any", "entry": "@bir"}
        return [str(vm), "run", str(direct / "program.bir")], space | {"overhead_fraction": overhead}, target
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read("bpack.json"))
        target = select_target(manifest)
        if target is None:
            raise ValueError("no target for this platform")
        for file in target["files"]:
            path = direct / file["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open("blobs/" + file["sha256"]) as src, path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if file["executable"]:
                path.chmod(0o755)
        payload = sum(i.compress_size for i in z.infolist() if i.filename.startswith("blobs/"))
    command = [str(direct / target["entry"])]
    command += [str(direct / a[6:]) if a.startswith("@file:") else a for a in target.get("args", [])]
    space = {"format": "zip", "bytes": len(data), "payload_bytes": payload,
             "overhead_fraction": (len(data) - payload) / payload}
    return command, space, {k: target[k] for k in ("os", "arch", "entry")}


# ---------------------------------------------------------------- native code check

ELF = {0x3E: "amd64", 0xB7: "arm64"}
MACHO = {0x01000007: "amd64", 0x0100000C: "arm64"}
PE = {0x8664: "amd64", 0xAA64: "arm64"}


def binary_arch(path):
    """Architectures of a native code file, () for neutral or non-native files, None if unknown."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
            if head[:4] == b"\x7fELF":
                (m,) = struct.unpack_from("<H" if head[5] == 1 else ">H", head, 18)
                return (ELF.get(m, f"elf-{m:#x}"),)
            magic = head[:4]
            if magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
                (cpu,) = struct.unpack_from("<I", head, 4)
                return (MACHO.get(cpu, f"macho-{cpu:#x}"),)
            if magic in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
                (count,) = struct.unpack_from(">I", head, 4)
                if count > 30:  # also the magic of Java class files
                    return ()
                size = 20 if magic == b"\xca\xfe\xba\xbe" else 32
                return tuple(MACHO.get(struct.unpack_from(">I", head, 8 + i * size)[0], "macho-other")
                             for i in range(count))
            if head[:2] == b"MZ":
                (pe,) = struct.unpack_from("<I", head, 0x3C)
                f.seek(pe)
                header = f.read(264)
                if header[:4] != b"PE\0\0":
                    return ()
                (m,) = struct.unpack_from("<H", header, 4)
                (opt_magic,) = struct.unpack_from("<H", header, 24)
                clr = 24 + (224 if opt_magic == 0x20B else 208)  # data directory 14 (CLI header)
                cli = struct.unpack_from("<II", header, clr) if len(header) >= clr + 8 else (0, 0)
                if cli[0]:
                    if m == 0x14C:
                        return ()  # architecture-neutral .NET IL
                    # ReadyToRun code for another OS stores machine XOR an OS constant.
                    for os_mark in (0, 0x7B79, 0x4644, 0x1993, 0xADC4):
                        if m ^ os_mark in PE:
                            return (PE[m ^ os_mark],)
                return (PE.get(m, f"pe-{m:#x}"),)
    except (OSError, struct.error, IndexError):
        return None
    return ()


def native_check(direct, vm):
    arch = machine()
    found, foreign = 0, []
    for path in [Path(vm)] + [p for p in direct.rglob("*") if p.is_file()]:
        kinds = binary_arch(path)
        if not kinds:
            continue
        found += 1
        if arch not in kinds:
            foreign.append({"path": str(path.relative_to(direct)) if path != Path(vm) else "bvm", "arch": kinds})
    return {"native_files": found, "foreign": foreign[:20], "foreign_count": len(foreign), "passed": not foreign}


# ---------------------------------------------------------------- one observation

def tree_rss(proc):
    import psutil
    total = 0
    try:
        procs = [proc] + proc.children(recursive=True)
    except psutil.Error:
        return None
    for p in procs:
        try:
            total += p.memory_info().rss
        except psutil.Error:
            pass
    return total // 1024 or None


def observe(cmd, cwd, env, name, timeout=300):
    import psutil
    lines = queue.Queue()
    with tempfile.TemporaryFile() as err:
        started = time.perf_counter_ns()
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                cwd=cwd, env=env, bufsize=0)
        handle = psutil.Process(proc.pid)

        def reader():
            for raw in proc.stdout:
                lines.put((time.perf_counter_ns(), raw.decode(errors="replace").strip()))
            lines.put((time.perf_counter_ns(), None))

        def line():
            return lines.get(timeout=timeout)

        stop = threading.Event()
        peak = 0

        def sample():
            nonlocal peak
            while not stop.is_set():
                peak = max(peak, tree_rss(handle) or 0)
                stop.wait(0.002)

        threads = [threading.Thread(target=reader, daemon=True), threading.Thread(target=sample, daemon=True)]
        for t in threads:
            t.start()
        report = {}
        try:
            at, first = line()
            report["startup_ms"] = (at - started) / 1e6
            if first != READY[name]:
                raise RuntimeError(f"ready marker was {first!r}")
            time.sleep(0.05)
            report["ready_rss_kib"] = tree_rss(handle)
            begin = time.perf_counter_ns()
            proc.stdin.write(b"compute\n")
            proc.stdin.flush()
            at, output = line()
            report["steady_ms"] = (at - begin) / 1e6
            proc.wait(timeout=timeout)
            _, tail = line()
            report["total_ms"] = (time.perf_counter_ns() - started) / 1e6
            report["output"] = output
            report["correct"] = proc.returncode == 0 and output == ORACLES[name] and tail is None
        except Exception as exc:  # noqa: BLE001 - every failure is an observation
            report.update(correct=False, error=repr(exc))
        finally:
            if proc.poll() is None:
                for child in handle.children(recursive=True) if handle.is_running() else []:
                    child.kill()
                proc.kill()
                proc.wait()
            stop.set()
            threads[1].join()
            proc.stdin.close()
            report["peak_rss_kib"] = peak or None
        if not report["correct"]:
            err.seek(0)
            report["diagnostic"] = err.read()[-3000:].decode(errors="replace")
        return report


# ---------------------------------------------------------------- offline runs

def offline_run(vm, archive, cwd, env, name):
    """Run the package once with networking disabled for this process tree."""
    command = [str(vm), "run", str(archive)]
    probe = None
    if WINDOWS:
        return windows_offline(vm, archive, cwd, env, name)
    if sys.platform == "linux":
        # A new network namespace has only a downed loopback device. Ubuntu runners
        # restrict unprivileged user namespaces, so enter it as root and drop back.
        tool = shutil.which
        wrap = [tool("unshare"), "-n"]
        if os.geteuid() != 0:
            wrap = [tool("sudo"), *wrap, tool("setpriv"), f"--reuid={os.getuid()}", f"--regid={os.getgid()}",
                    "--clear-groups"]
        wrap += [tool("env"), "-i", *[f"{k}={v}" for k, v in env.items()]]
    else:
        wrap = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]
    blocked = subprocess.run(wrap + [sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=60)
    obs = observe(wrap + command, cwd, env, name)
    return {"probe_blocked": blocked.returncode == 3, "probe": blocked.stdout.strip()[-300:],
            "correct": obs["correct"], "diagnostic": obs.get("diagnostic", obs.get("error", ""))[-1500:],
            "ok": blocked.returncode == 3 and obs["correct"]}


PROBE = """
import socket, sys
try:
    socket.create_connection(("1.1.1.1", 443), timeout=5).close()
except OSError as exc:
    print("blocked:", exc); sys.exit(3)
print("connected"); sys.exit(0)
"""


def windows_offline(vm, archive, cwd, env, name):
    # Block outbound traffic for every executable bvm and the package can start.
    cache = Path(env["BPACK_CACHE"])
    obs = observe([str(vm), "run", str(archive)], cwd, env, name)  # materialize this cache
    programs = [str(vm), sys.executable] + [str(p) for p in (cache / "targets").rglob("*.exe")]
    rule = "bpack-series2-" + name
    script = "; ".join(
        f"New-NetFirewallRule -DisplayName '{rule}' -Direction Outbound -Action Block -Program '{p}' | Out-Null"
        for p in programs)
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    try:
        blocked = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=60)
        obs = observe([str(vm), "run", str(archive)], cwd, env, name)
    finally:
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Remove-NetFirewallRule -DisplayName '{rule}'"], check=False)
    return {"probe_blocked": blocked.returncode == 3, "probe": (blocked.stdout + blocked.stderr).strip()[-300:],
            "blocked_programs": len(programs), "correct": obs["correct"],
            "diagnostic": obs.get("diagnostic", obs.get("error", ""))[-1500:],
            "ok": blocked.returncode == 3 and obs["correct"]}


# ---------------------------------------------------------------- budgets

def gates(runs):
    out = []

    def values(mode, caller, stat):
        return [r[stat] for r in runs if (mode is None or r["mode"] == mode) and r["caller"] == caller
                and r.get("correct") and r.get(stat) is not None]

    for mode, extra in (("first", lambda d: max(0.10 * d, 100.0)), ("warm", lambda d: max(0.05 * d, 10.0))):
        d, p = values(mode, "direct", "startup_ms"), values(mode, "pack", "startup_ms")
        out.append(gate(f"{mode}_startup_ms", d, p, statistics.median, extra))
        d, p = values(mode, "direct", "peak_rss_kib"), values(mode, "pack", "peak_rss_kib")
        out.append(gate(f"{mode}_peak_rss_kib", d, p, statistics.median, lambda d: max(0.05 * d, 10240.0)))
    d, p = values(None, "direct", "steady_ms"), values(None, "pack", "steady_ms")
    out.append(gate("runtime_after_start_ms", d, p, min, lambda d: 0.01 * d, expected=2 * PAIRS))
    return out


def gate(metric, direct, pack, estimate, allowance, expected=PAIRS):
    if len(direct) != expected or len(pack) != expected:
        return {"metric": metric, "passed": False, "status": "incomplete",
                "observations": [len(direct), len(pack)]}
    d, p = estimate(direct), estimate(pack)
    ceiling = d + allowance(d)
    return {"metric": metric, "direct": d, "pack": p, "ceiling": ceiling, "extra": p - d,
            "passed": p <= ceiling}


# ---------------------------------------------------------------- measuring

def client_env(cwd, cache):
    env = {"PATH": str(cwd / "no-tools"), "HOME": str(cwd), "LANG": "C.UTF-8", "BPACK_CACHE": str(cache),
           "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    if WINDOWS:
        for key in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "NUMBER_OF_PROCESSORS",
                    "PROCESSOR_ARCHITECTURE"):
            if key in os.environ:
                env[key] = os.environ[key]
        env["USERPROFILE"] = str(cwd)
        env["LOCALAPPDATA"] = str(cwd / "AppData")
    return env


def direct_env(env, root):
    # The same environment bvm gives the package entry.
    return {**env, "BPACK_ROOT": str(root), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}


def measure(args):
    vm = args.engine.resolve()
    study = args.workspace.resolve()
    study.mkdir(parents=True, exist_ok=False)
    cwd = study / "client"
    cwd.mkdir()
    (cwd / "bpack_plugin.py").write_text("raise RuntimeError('unexpected environment plugin')\n")
    (cwd / "series_ready.py").write_text("raise RuntimeError('unexpected environment module')\n")
    absent = {tool: shutil.which(tool) for tool in ("python3.12", "node", "go", "cargo", "dotnet")}
    report = {
        "series": 2, "smoke": args.smoke, "platform": f"{goos()}-{machine()}",
        "platform_detail": platform.platform(), "processor": platform.processor(),
        "harness_python": sys.version, "engine_sha256": digest(vm),
        "protocol_sha256": digest(HERE / "PROTOCOL.md") if (HERE / "PROTOCOL.md").exists() else None,
        "seal": json.loads((args.packages / "seal.json").read_text()),
        "tools_still_on_path": {k: v for k, v in absent.items() if v},
        "removed": args.removed.read_text().splitlines() if args.removed else None,
        "packages": {},
    }

    def save():
        args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")

    for name in ORACLES:
        archive = args.packages / (name + ".bpack")
        if digest(archive) != report["seal"]["packages"][name]:
            raise ValueError(f"{name}.bpack differs from the sealed package")
        direct = study / ("direct-" + name)
        command, space, target = reconstruct(archive, direct, vm)
        if args.smoke:  # correctness only: no budget quantity before registration
            space = {"format": space["format"]}
        else:
            space["format_passed"] = space["overhead_fraction"] <= 0.05
        entry = {"archive": space,
                 "target": target, "native": native_check(direct, vm), "runs": []}
        report["packages"][name] = entry
        packaged = [str(vm), "run", str(archive)]
        root = direct
        if args.smoke:
            obs = observe(packaged, cwd, client_env(cwd, study / ("smoke-" + name)), name)
            entry["runs"].append({"mode": "first", "caller": "pack", **strip(obs)})
            obs = observe(command, cwd, direct_env(client_env(cwd, study / "unused"), root), name)
            entry["runs"].append({"mode": "first", "caller": "direct", **strip(obs)})
        else:
            warm = study / ("warm-" + name)
            for mode in ("first", "warm"):
                if mode == "warm":
                    entry["warmup"] = observe(packaged, cwd, client_env(cwd, warm), name)["correct"]
                for i in range(PAIRS):
                    cache = warm if mode == "warm" else study / f"first-{name}-{i}"
                    for caller in (("direct", "pack") if i % 2 == 0 else ("pack", "direct")):
                        env = client_env(cwd, cache)
                        obs = observe(command if caller == "direct" else packaged, cwd,
                                      direct_env(env, root) if caller == "direct" else env, name)
                        entry["runs"].append({"mode": mode, "caller": caller, "pair": i + 1, **obs})
                    if mode == "first":
                        shutil.rmtree(cache, ignore_errors=True)
                    save()
            entry["gates"] = gates(entry["runs"])
        entry["offline"] = offline_run(vm, archive, cwd, client_env(cwd, study / ("offline-" + name)), name)
        print(name, "correct" if all(r["correct"] for r in entry["runs"]) else "WRONG",
              "offline ok" if entry["offline"]["ok"] else "offline FAILED",
              "native" if entry["native"]["passed"] else "FOREIGN", flush=True)
        save()

    # Concurrent cold starts: every package at once from one new cache, then four copies of one.
    def burst(names, cache):
        env = client_env(cwd, cache)
        with ThreadPoolExecutor(len(names)) as pool:
            jobs = [pool.submit(observe, [str(vm), "run", str(args.packages / (n + ".bpack"))], cwd, env, n)
                    for n in names]
            return [{"package": n, **strip(j.result())} for n, j in zip(names, jobs)]

    mixed = burst(list(ORACLES), study / "concurrent-all")
    same = burst(["numpy"] * 4, study / "concurrent-numpy")
    after = burst(list(ORACLES), study / "concurrent-all")  # warm starts from the shared cache
    report["concurrent"] = {"all_cold": mixed, "same_cold": same, "all_warm_after": after,
                            "passed": all(r["correct"] for r in mixed + same + after)}
    checks = []
    for name, entry in report["packages"].items():
        checks.append({"package": name, "metric": "correct_results",
                       "passed": all(r["correct"] for r in entry["runs"]) and entry.get("warmup", True)})
        checks.append({"package": name, "metric": "offline", "passed": entry["offline"]["ok"]})
        checks.append({"package": name, "metric": "native_execution", "passed": entry["native"]["passed"]})
        if not args.smoke:
            checks.append({"package": name, "metric": "format_overhead",
                           "value": entry["archive"]["overhead_fraction"], "ceiling": 0.05,
                           "passed": entry["archive"]["format_passed"]})
            checks.extend({"package": name, **g} for g in entry["gates"])
    checks.append({"package": "*", "metric": "concurrent_starts", "passed": report["concurrent"]["passed"]})
    checks.append({"package": "*", "metric": "toolchains_absent", "passed": not report["tools_still_on_path"]})
    report["checks"] = checks
    report["overruns"] = [c for c in checks if not c["passed"]]
    report["passed"] = not report["overruns"]
    save()
    print(json.dumps({"platform": report["platform"], "passed": report["passed"],
                      "overruns": report["overruns"]}, indent=1))
    return 0 if report["passed"] or not args.strict else 1


def strip(obs):
    """Smoke runs and concurrent bursts keep correctness only."""
    keep = ("correct", "output", "error", "diagnostic")
    return {k: v for k, v in obs.items() if k in keep}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("seal")
    s.add_argument("--engine", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    m = sub.add_parser("measure")
    m.add_argument("--engine", type=Path, required=True)
    m.add_argument("--packages", type=Path, required=True)
    m.add_argument("--workspace", type=Path, required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--removed", type=Path, help="file listing removed toolchain paths, one per line")
    m.add_argument("--smoke", action="store_true")
    m.add_argument("--strict", action="store_true", help="exit 1 when any check fails")
    args = parser.parse_args()
    return seal(args) if args.command == "seal" else measure(args)


if __name__ == "__main__":
    raise SystemExit(main())
