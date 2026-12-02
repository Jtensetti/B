"""Measure resident and private bytes while a sealed Windows client is waiting."""

from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

import psutil


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def pack(client, archive, arch):
    files = []
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("client.exe", client.read_bytes()), ("instrument.dat", bytes(range(256)) * 32768)):
            digest = hashlib.sha256(data).hexdigest()
            files.append(dict(path=name, size=len(data), sha256=digest, executable=name.endswith(".exe")))
            z.writestr("blobs/" + digest, data)
        target = dict(os="windows", arch=arch, entry="client.exe", files=files)
        z.writestr("bpack.json", json.dumps(dict(format="bpack", version=1, edition="0.37", targets=[target])))


def sample(launcher):
    processes = []
    for process in [launcher, *launcher.children(recursive=True)]:
        with suppress(psutil.Error):
            info = process.memory_info()
            processes.append(dict(pid=process.pid, rss=info.rss, private=info.private))
    return dict(launcher=processes[0] if processes and processes[0]["pid"] == launcher.pid else None,
                tree_rss=sum(p["rss"] for p in processes), processes=processes)


def launch(engine, package, cwd):
    row = {"complete": False, "held": []}
    started = time.perf_counter()
    p = subprocess.Popen([str(engine), "run", str(package)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=dict(os.environ, BPACK_CACHE=str(cwd / "cache")))
    launcher = psutil.Process(p.pid)
    finished = threading.Event()
    peak = 0

    def monitor():
        nonlocal peak
        while not finished.is_set():
            with suppress(psutil.Error):
                peak = max(peak, sample(launcher)["tree_rss"])
            finished.wait(0.005)

    def stop():
        with suppress(psutil.Error):
            for child in launcher.children(recursive=True):
                with suppress(psutil.Error):
                    child.kill()
        with suppress(OSError):
            p.kill()

    watchdog = threading.Timer(45, stop)
    watchdog.start()
    observer = threading.Thread(target=monitor)
    observer.start()
    try:
        row["ready"] = p.stdout.readline().decode().strip()
        ready = time.perf_counter()
        row["startup_ms"] = 1000 * (ready - started)
        if row["ready"] != "ready":
            return row
        for offset in (0.05, 0.15, 0.30):
            time.sleep(max(0, ready + offset - time.perf_counter()))
            row["held"].append(dict(after_ready_ms=round((time.perf_counter()-ready)*1000, 3),
                                    **sample(launcher)))
        sent = time.perf_counter()
        out, err = p.communicate(input=b"compute\n", timeout=10)
        row.update(output=out.decode().strip(), exit=p.returncode, stderr=err.decode(errors="replace")[-512:],
                   compute_and_exit_ms=(time.perf_counter()-sent)*1000)
        row["complete"] = (row["output"] == "1069547520" and row["exit"] == 17
                           and len(row["held"]) == 3 and all(s["launcher"] for s in row["held"]))
    except (OSError, psutil.Error, subprocess.TimeoutExpired) as error:
        row["error"] = repr(error)
    finally:
        watchdog.cancel()
        if p.poll() is None:
            stop()
        p.wait()
        finished.set()
        observer.join()
        row["sampled_peak_tree_rss"] = peak
        for pipe in (p.stdin, p.stdout, p.stderr):
            pipe.close()
    return row


def main(base, change, client, out):
    arch = os.environ["STUDY_ARCH"]
    if os.environ["GITHUB_RUN_ATTEMPT"] != "1" or platform.machine().lower() != arch:
        raise ValueError("unexpected attempt or architecture")
    record = dict(revision=os.environ["GITHUB_SHA"], run_id=int(os.environ["GITHUB_RUN_ID"]),
                  baseline_revision="320694e12406bc558165c3e4cbb6efe42f10ca05", architecture=arch,
                  binaries={k:sha(p) for k,p in (("base",base),("change",change),("client",client))}, pairs=[])
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        archive = root / "instrument.bpack"
        pack(client, archive, arch)
        record["archive_sha256"] = sha(archive)
        for i in range(1, 8):
            order = ["base","change"] if i%2 else ["change","base"]
            pair = dict(pair=i, order=order)
            for name in order:
                with tempfile.TemporaryDirectory(dir=root) as cache:
                    pair[name] = launch(base if name == "base" else change, archive, Path(cache))
            record["pairs"].append(pair)
            out.write_text(json.dumps(record, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:]))
