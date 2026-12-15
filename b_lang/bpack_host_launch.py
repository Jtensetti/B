"""Bind the frozen edition's host transports to their bundled native executables."""

import atexit
import json
import os
from pathlib import Path
import subprocess
import sys
import threading


def _close(proc):
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _start(command):
    env = os.environ.copy()
    # PyInstaller's private loader paths and host-level .NET hooks belong to
    # neither the Go/Rust workers nor the self-contained .NET runtimes.
    for key in list(env):
        if key.upper().startswith(("DOTNET_", "CORECLR_", "COR_")):
            del env[key]
    if Path(command[0]).name.lower() in {"dotnet", "dotnet.exe"}:
        env["DOTNET_ROOT"] = str(Path(command[0]).parent)
        env["DOTNET_MULTILEVEL_LOOKUP"] = "0"
    if hasattr(sys, "_MEIPASS"):
        env.pop("LD_LIBRARY_PATH", None)
    worker = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8", bufsize=1, env=env)
    atexit.register(_close, worker)
    return worker


def bind_hosts():
    root = Path(sys.executable).resolve().parent.parent / "hosts"
    manifest = json.loads((root / "hosts.json").read_text(encoding="utf-8"))

    def command(key):
        return root / manifest[key]

    def native_session(self, exe):
        self.proc = _start([exe])
        self.lock = threading.Lock()

    if any(key.startswith("go:") for key in manifest):
        from b_lang import goadapter
        goadapter.host = lambda path: command("go:" + path)
        goadapter._GoProcess.__init__ = native_session
        shared = {key[3:] for key, file in manifest.items()
                  if key.startswith("go:") and file in ("go-combined", "go-combined.exe")}
        if shared:
            ordinary = goadapter.go_module
            session = None
            lock = threading.Lock()

            class Combined:
                def call(self, label, name, args):
                    nonlocal session
                    with lock:
                        if session is None:
                            session = goadapter._GoProcess(command("go:" + label))
                    return session.call(label, name, args, qualified=True)

            def load(path):
                module = ordinary(path)
                if path in shared:
                    module._process = Combined()
                return module

            goadapter.go_module = load
    if "go-stdlib" in manifest:
        from b_lang import goruntime
        goruntime.ensure_binary = lambda: command("go-stdlib")
    if any(key.startswith("rust:") for key in manifest):
        from b_lang import rustadapter
        rustadapter.host = lambda path: command("rust:" + path)
        rustadapter._RustProcess.__init__ = native_session
    if "rs-stdlib" in manifest:
        from b_lang import rsruntime
        rsruntime.ensure_binary = lambda: command("rs-stdlib")
    if "cs" in manifest:
        from b_lang import csadapter
        csadapter.assembly = lambda path: command("cs:" + path)

        def cs_session(self, dll):
            self.proc = _start([*(root / part for part in manifest["cs"]), dll])
            self.lock = threading.Lock()

        csadapter._CsProcess.__init__ = cs_session
    if "net" in manifest:
        from b_lang import runtime

        def net_session(self):
            self.proc = _start([root / part for part in manifest["net"]])

        runtime._DotNetClient.__init__ = net_session
