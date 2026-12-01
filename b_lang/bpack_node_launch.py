"""Start the archived Node worker with its own executable and package search root."""
import atexit
import json
import os
from pathlib import Path
import subprocess
import sys


def sealed_node_env():
    env = os.environ.copy()
    for key in ("NODE_OPTIONS", "NODE_PATH", "NODE_COMPILE_CACHE"):
        env.pop(key, None)
    return env


def open_sealed_worker(root: Path):
    node = root / "node"
    metadata = json.loads((node / "snapshot.json").read_text(encoding="utf-8"))
    bindir = node / "bin"
    executable = bindir / ("node.exe" if os.name == "nt" else "node")
    command = [str(executable), "--no-global-search-paths", "--require", str(node / "guard.cjs"),
               str(node / "host.cjs"), str(node / metadata["anchor"])]
    env = sealed_node_env()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    # PyInstaller's private loader paths belong to the Python process.
    if hasattr(sys, "_MEIPASS"):
        if env.get("LD_LIBRARY_PATH_ORIG"):
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
    worker = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8", bufsize=1, env=env)
    atexit.register(_finish, worker)
    return worker


def _finish(worker):
    """Close the worker's input and wait, so its executable is not in use after the program ends."""
    try:
        worker.stdin.close()
    except OSError:
        pass
    try:
        worker.wait(timeout=10)
    except subprocess.TimeoutExpired:
        worker.kill()
        worker.wait()
