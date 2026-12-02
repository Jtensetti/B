"""One recipient, in an OS-enforced offline environment. Retain every observation."""

import concurrent.futures
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import traceback
import time
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    CASES,
    HERE,
    PAIRS,
    RECIPIENT_NODE,
    RECIPIENT_PYTHON,
    digest,
    historical_tools,
    lane,
    native_target,
    provenance,
    require,
)

from setup_io import EVENTS, reset, write

TOOLS = historical_tools()
PROBE = """import socket, sys
try:
    s = socket.create_connection((sys.argv[1], 443), timeout=5)
    s.close()
except OSError as exc:
    print(str(exc))
    sys.exit(41)
"""
BURSTS = (("all_cold", CASES), ("all_warm", CASES), ("same_cold", ("numpy",) * 4))


def check_net(address):
    p = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, address],
        text=True,
        capture_output=True,
        timeout=12,
    )
    return {"code": p.returncode, "message": (p.stdout + p.stderr).strip()}


def checked_path(root, relative):
    path = (root / relative).resolve()
    require(path.is_relative_to(root) and path != root, "archive path outside baseline")
    return path


def target_info(archive, label):
    with zipfile.ZipFile(archive) as z:
        raw = z.read("bpack.json")
    key = hashlib.sha256(raw).hexdigest()
    system, arch = native_target(label)
    found = [
        t for t in json.loads(raw)["targets"] if (t["os"], t["arch"]) == (system, arch)
    ]
    require(len(found) == 1, "matching native target missing or ambiguous")
    return key + "-" + system + "-" + arch, found[0]


def direct_payload(archive, root, vm, label):
    root.mkdir()
    with archive.open("rb") as f:
        header = f.read(6)
    if header[:2] == b"B2":
        compressed = archive.read_bytes()[6:]
        d = zlib.decompressobj(-15)
        raw = d.decompress(compressed) + d.flush()
        require(
            d.eof
            and not d.unused_data
            and struct.pack("<I", zlib.crc32(compressed)) == header[2:],
            "invalid compact baseline",
        )
        (root / "program.bir").write_bytes(raw)
        return [str(vm), "run", str(root / "program.bir")], {
            "os": "any",
            "arch": "any",
            "entry": "@bir",
        }
    _, target = target_info(archive, label)
    with zipfile.ZipFile(archive) as z:
        for record in target["files"]:
            dest = checked_path(root, record["path"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open("blobs/" + record["sha256"]) as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst, length=1 << 20)
            require(
                dest.stat().st_size == record["size"]
                and digest(dest) == record["sha256"],
                "incorrect baseline file " + record["path"],
            )
            dest.chmod(0o755 if record["executable"] else 0o644)
    entry = str(checked_path(root, target["entry"]))
    args = [
        str(checked_path(root, arg[6:])) if arg.startswith("@file:") else arg
        for arg in target.get("args", [])
    ]
    return [entry, *args], {k: target[k] for k in ("os", "arch", "entry")}


def observation(cmd, cwd, env, name):
    """Timestamp complete stdout lines; sample aggregate process-tree RSS on both sides."""
    import psutil

    with tempfile.TemporaryFile() as err:
        lines = queue.Queue()
        started = time.perf_counter_ns()
        process = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
        )
        handle = psutil.Process(process.pid)
        stop = threading.Event()
        peak = 0

        def read():
            for line in process.stdout:
                lines.put(
                    (
                        time.perf_counter_ns(),
                        line.decode("utf-8", errors="replace").rstrip("\r\n"),
                    )
                )
            lines.put((time.perf_counter_ns(), None))

        def sample():
            nonlocal peak
            while not stop.is_set():
                peak = max(peak, TOOLS.tree_rss(handle) or 0)
                stop.wait(0.002)

        reader = threading.Thread(target=read, daemon=True)
        sampler = threading.Thread(target=sample, daemon=True)
        reader.start()
        sampler.start()
        result = {"complete": False}
        try:
            at, first = lines.get(timeout=135)
            result.update(ready=first, startup_ms=(at - started) / 1e6)
            require(first == name + "-ready", "unexpected readiness marker")
            time.sleep(0.05)
            begin = time.perf_counter_ns()
            process.stdin.write(b"compute\n")
            process.stdin.flush()
            at, value = lines.get(timeout=135)
            result.update(output=value, steady_ms=(at - begin) / 1e6)
            process.wait(timeout=45)
            _, tail = lines.get(timeout=10)
            result.update(
                status=process.returncode,
                complete=(
                    process.returncode == 0 and value is not None and tail is None
                ),
            )
        except Exception as exc:
            result["error"] = repr(exc)
        finally:
            if process.poll() is None:
                with contextlib.suppress(psutil.Error):
                    for child in handle.children(recursive=True):
                        with contextlib.suppress(psutil.Error):
                            child.kill()
                process.kill()
                process.wait(timeout=15)
            stop.set()
            sampler.join(timeout=10)
            reader.join(timeout=5)
            process.stdin.close()
            process.stdout.close()
            result["peak_rss_kib"] = peak or None
            if not result["complete"]:
                err.seek(0)
                result["diagnostic"] = err.read()[-2000:].decode(errors="replace")
        return result


def observe(*args):
    try:
        return observation(*args)
    except Exception as exc:
        return {"complete": False, "error": repr(exc)}


def inside(packages, vm, work, out):
    r = json.loads(out.read_bytes())
    r["setup_events"] = EVENTS
    r["blocked"] = check_net(r["address"])
    write(out, r)
    require(
        r["blocked"]["code"] == 41 and r["unrestricted"]["code"] == 0,
        "network control failure",
    )
    label = r["platform"]
    cache = work / "cache"
    cwd = work / "client"
    cwd.mkdir()
    for module in (
        "signal_ready",
        "registry_reader",
        "taxonomy_plugins",
        "numpy",
        "scipy",
        "pandas",
        "sensor_merge",
        "clusters",
        "telemetry_fill",
    ):
        (cwd / (module + ".py")).write_text(
            "raise RuntimeError('loaded ambient provider')\n", encoding="utf-8"
        )
    for package in ("semver", "fastest-levenshtein"):
        module = cwd / "node_modules" / package
        module.mkdir(parents=True)
        (module / "index.js").write_text("throw Error('loaded ambient npm package');\n")
    env = TOOLS.client_env(cwd, cache)
    book = json.loads((packages / "deliveries.json").read_bytes())
    for name in CASES:
        case = r["cases"][name] = {"runs": []}
        try:
            archive = packages / (name + ".bpack")
            sealed = book["cases"][name]
            require(
                "error" not in sealed and digest(archive) == sealed["sha256"],
                "matching sealed delivery unavailable",
            )
            case["sha256"] = sealed["sha256"]
            direct = work / ("direct-" + name)
            cmd, target = direct_payload(archive, direct, vm, label)
            case["target"] = target
            kinds = TOOLS.binary_arch(cmd[0])
            arch = native_target(label)[1]
            case["native"] = {
                "entry_arch": kinds,
                "engine_arch": TOOLS.binary_arch(vm),
                "selector": book["seals"][label]["selector"],
            }
            require(
                kinds and arch in kinds and arch in case["native"]["engine_arch"],
                "unexpected machine code",
            )
            packaged = [str(vm), "run", str(archive)]
            reset(cache)
            case["offline"] = observe(packaged, cwd, env, name)
            for mode in ("cold", "warm"):
                if mode == "warm":
                    reset(cache)
                    case["warmup"] = observe(packaged, cwd, env, name)
                for i in range(PAIRS):
                    if mode == "cold":
                        reset(cache)
                    pair = {"mode": mode, "pair": i + 1}
                    for caller in (
                        ("direct", "pack") if i % 2 == 0 else ("pack", "direct")
                    ):
                        pair[caller] = (
                            observe(cmd, cwd, TOOLS.direct_env(env, direct), name)
                            if caller == "direct"
                            else observe(packaged, cwd, env, name)
                        )
                    case["runs"].append(pair)
                    write(out, r)
        except Exception as exc:
            case["error"] = repr(exc)
            case["traceback"] = traceback.format_exc()
        finally:
            direct = work / ("direct-" + name)
            if direct.is_dir():
                shutil.rmtree(direct, ignore_errors=True)
        write(out, r)
        print(name, len(case["runs"]), "pairs", case.get("error", ""), flush=True)
    for mode, names in BURSTS:
        if mode != "all_warm":
            reset(cache)
        barrier = threading.Barrier(len(names))

        def launch(name):
            barrier.wait(timeout=30)
            return observe(
                [str(vm), "run", str(packages / (name + ".bpack"))], cwd, env, name
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(names)) as pool:
            jobs = [pool.submit(launch, n) for n in names]
            r["bursts"][mode] = [
                dict(case=n, **job.result()) for n, job in zip(names, jobs)
            ]
        write(out, r)


def windows_images(packages, work, vm, label):
    images = {vm, Path(sys.executable), Path(sys._base_executable)}
    for name in CASES:
        path = packages / (name + ".bpack")
        if name == "pure" or not path.is_file():
            continue
        try:
            key, target = target_info(path, label)
        except ValueError:
            continue
        for record in target["files"]:
            if (
                record["path"].lower().endswith(".exe")
                or record["path"] == target["entry"]
            ):
                images.add(checked_path(work / ("direct-" + name), record["path"]))
                images.add(
                    checked_path(work / "cache" / "targets" / key, record["path"])
                )
    return sorted(map(str, images))


def main(packages, vm, work, out):
    work.mkdir(parents=True, exist_ok=False)
    label = lane()
    r = dict(provenance(), platform=label, cases={}, bursts={}, system=sys.platform)
    write(out, r)
    try:
        book = json.loads((packages / "deliveries.json").read_bytes())
        require(all(book[k] == v for k, v in provenance().items()), "foreign assembly")
        seal = book["seals"][label]
        r["engine"] = digest(vm)
        vm.chmod(0o755)
        r["ambient"] = {
            "python": sys.version.split()[0],
            "node": subprocess.check_output(["node", "--version"], text=True).strip(),
            "original_modules": {
                m: importlib.util.find_spec(m) is not None
                for m in (
                    "numpy",
                    "scipy",
                    "pandas",
                    "sensor_merge",
                    "clusters",
                    "telemetry_fill",
                    "registry_reader",
                    "taxonomy_plugins",
                    "signal_ready",
                )
            },
            "sources_visible": (HERE / "fixtures").exists(),
            "npm_visible": (HERE / "../node-interop/node_modules").exists(),
        }
        a = r["ambient"]
        require(
            r["engine"] == seal["engine"]
            and sys.version_info[:3] == RECIPIENT_PYTHON
            and a["node"] == RECIPIENT_NODE
            and a["python"] != seal["python"]
            and a["node"] != seal["node"]
            and not any(a["original_modules"].values())
            and not a["sources_visible"]
            and not a["npm_visible"],
            "recipient failed runtime removal/upgrade controls",
        )
        ip = socket.getaddrinfo("github.com", 443, socket.AF_INET, socket.SOCK_STREAM)[
            0
        ][4][0]
        r.update(address=ip, unrestricted=check_net(ip))
        require(r["unrestricted"]["code"] == 0, "unrestricted network control failed")
        command = [
            sys.executable,
            "-I",
            str(Path(__file__).resolve()),
            "inside",
            *map(str, (packages, vm, work, out)),
        ]
        if sys.platform == "win32":
            images = windows_images(packages, work, vm, label)
            write(work / "images.json", images)
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(HERE / "firewall.ps1"),
                    "-Images",
                    str(work / "images.json"),
                ],
                check=True,
            )
            r["firewall_images"] = images
        elif sys.platform == "linux":
            command = [
                "sudo",
                "-n",
                shutil.which("unshare"),
                "--net",
                shutil.which("setpriv"),
                f"--reuid={os.getuid()}",
                f"--regid={os.getgid()}",
                "--clear-groups",
                *command,
            ]
        else:
            command = [
                "/usr/bin/sandbox-exec",
                "-p",
                "(version 1)(allow default)(deny network*)",
                *command,
            ]
        write(out, r)
        # The child has no network and needs only the already verified receipt and local files.
        p = subprocess.run(command)
        if p.returncode:
            r = json.loads(out.read_bytes())
            r["error"] = "isolated harness exit " + str(p.returncode)
            write(out, r)
    except Exception as exc:
        r["error"] = repr(exc)
        write(out, r)
        print(r["error"], flush=True)


if __name__ == "__main__":
    action = sys.argv[1]
    ({"inside": inside, "measure": main}[action])(
        *(Path(x).resolve() for x in sys.argv[2:])
    )
