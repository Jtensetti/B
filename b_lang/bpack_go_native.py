"""Build the opt-in Preview runner for a Hive containing only hosted Go calls."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PureWindowsPath

from .types import BError


def check_project(edition, output, config, *, flag="--go-native"):
    if sys.platform not in ("linux", "darwin") or edition != "0.39-preview" or output.suffix.lower() != ".hive":
        raise BError("E_GO_NATIVE", f"{flag} requires a 0.39-preview .hive on Linux or macOS")
    if any(config.get(k) for k in ("libraries", "bindings", "adapters", "examples")):
        raise BError("E_GO_NATIVE", f"{flag} does not support linked libraries, bindings or compatibility examples")


def check_imports(ir, imports, *, flag="--go-native"):
    if not imports or any(backend != "go" for backend, _ in imports):
        raise BError("E_GO_NATIVE", f"{flag} requires at least one Go import and no other backends")
    if any(Path(path).is_absolute() or PureWindowsPath(path).anchor for _, path in imports):
        raise BError("E_GO_NATIVE", "Use a relative Go module path or a package name")
    if any(not symbol["path"].startswith("go:") for symbol in ir.get("foreign_symbols", ())):
        raise BError("E_GO_NATIVE", "Every foreign call must use a Go package")


def snapshot(stage, *, ir=None):
    """Reuse the checked worker's host snapshot, including its exact package selection."""
    stage = stage.resolve(strict=True)
    program, hosts = stage / "program.bir", stage / "hosts" / "hosts.json"
    if not program.is_file() or not hosts.is_file():
        raise BError("E_GO_NATIVE", "Missing checked program or Go host manifest")
    go = shutil.which("go")
    if go is None:
        raise BError("E_GO_NATIVE", "A local Go toolchain is required to build the Hive runner")
    src = Path(__file__).resolve().with_name("nativevm")
    runner = stage / "bee-go-runner"
    env = dict(os.environ, GOWORK="off", GOPROXY="off", CGO_ENABLED="0", GOTOOLCHAIN="local",
               GOFLAGS="", GOENV="off")
    for key in ("GOOS", "GOARCH"):
        env.pop(key, None)
    try:
        with tempfile.TemporaryDirectory(prefix="bee-link-", dir=stage.parent) as tmp:
            flags = []
            if ir is not None:
                from .bpack_go_linked import overlay
                flags = ["-overlay", str(overlay(Path(tmp), src, ir, hosts))]
            built = subprocess.run([go, "build", *flags, "-mod=vendor", "-trimpath", "-buildvcs=false",
                                    "-ldflags=-s -w", "-tags", "bee_pure_runner,bee_go_host", "-o", runner, "."],
                                   cwd=src, env=env, input=b"", capture_output=True, timeout=300)
        if built.returncode or not runner.is_file():
            message = built.stderr.decode("utf-8", "replace").strip()[-1000:]
            raise BError("E_GO_NATIVE", f"Go runner build failed: {message}")
        checked = subprocess.run([runner, "--check", program, hosts], cwd=stage, input=b"",
                                 env={"PATH": "", "HOME": str(stage.parent)}, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BError("E_GO_NATIVE", f"Cannot build or preflight the Go runner: {exc}") from exc
    if checked.returncode or checked.stdout or checked.stderr:
        message = checked.stderr.decode("utf-8", "replace").strip()[-1000:]
        raise BError("E_GO_NATIVE", f"Go runner preflight failed: {message or 'unexpected runner response'}")
    return runner.name, ["@file:program.bir", "@file:hosts/hosts.json"]
