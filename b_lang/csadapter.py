"""C# as a relative: read a local project's public static methods by .NET reflection, call them across JSON lines.

`use cs:"./pricing" as p` builds the C# project in that directory (a folder with one .csproj) and borrows
every public static method of its public static classes, as `p.Rates.Discount(...)`. Overloaded, generic
and out/ref methods are left out, and so is any method whose types B cannot represent.

Type mapping: int, long, short, byte, BigInteger -> Int; double, float, decimal -> Float; string, Guid and DateTimeOffset -> Text; bool -> Bool;
T[] and List<T> -> List[T]; Dictionary<string, T> -> Dict[Text, T]; T? (Nullable) -> Option[T].
DateTimeOffset uses a round-trip string with seven fractional digits and a numeric offset.
An exception stops the program with its type and message, or gives none with `foreign ... on error`.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .host_sources import host_directory
from .types import BError, Signature, parse_descriptor

_HOST_PROJECT = host_directory("cs") / "B.CsHost.csproj"
_CACHE = Path(os.environ.get("B_CACHE_DIR", Path.home() / ".cache" / "b")) / "cs-v2"


@dataclass(frozen=True)
class CsFunction:
    name: str
    signature: Signature


def _dotnet() -> str:
    exe = shutil.which("dotnet")
    if not exe:
        raise BError("E_IMPORT", "The .NET SDK is required for cs: imports (dotnet not found)")
    return exe


def _env() -> dict:
    env = dict(os.environ)
    env.update(DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1", DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1")
    return env


def _literal_projects(folder: Path):
    """Follow ordinary literal .csproj ProjectReferences, not MSBuild expressions."""
    pending = sorted(folder.glob("*.csproj"))
    visited = set()
    while pending:
        project = pending.pop().resolve()
        if project in visited or not project.is_file():
            continue
        visited.add(project)
        yield project.parent
        try:
            root = ElementTree.parse(project).getroot()
        except ElementTree.ParseError:
            continue  # Report malformed projects through the normal build.
        for item in root.iter():
            if item.tag.rsplit("}", 1)[-1] != "ProjectReference":
                continue
            for value in item.attrib.get("Include", "").split(";"):
                value = value.strip()
                if not value or any(mark in value for mark in ("$(", "@(", "%", "*", "?")):
                    continue
                target = project.parent / value.replace("\\", "/")
                if target.suffix.lower() == ".csproj":
                    pending.append(target)


def _digest(folder: Path, *, provider=False) -> str:
    digest = hashlib.sha256()
    config_names = {"packages.lock.json", "nuget.config", "global.json", "directory.packages.props",
                    "directory.build.props", "directory.build.targets"}

    def include(name, file):
        digest.update(name.encode() + b"\0" + hashlib.sha256(file.read_bytes()).digest())

    def collect(path, prefix):
        for file in sorted(path.rglob("*")):
            relative = file.relative_to(path)
            if not file.is_file() or {"bin", "obj"} & set(relative.parts):
                continue
            if file.suffix in (".cs", ".csproj") or (provider and
                    (file.suffix.lower() in (".props", ".targets") or file.name.lower() in config_names)):
                include(prefix + relative.as_posix(), file)
        if provider:
            # MSBuild and NuGet may inherit configuration from ancestor directories.
            ancestor_configs = ["Directory.Build.props", "Directory.Build.targets", "Directory.Packages.props",
                                "NuGet.Config", "NuGet.config", "nuget.config", "global.json"]
            for depth, parent in enumerate(path.parents, 1):
                for name in ancestor_configs:
                    file = parent / name
                    if file.is_file():
                        include(f"{prefix}ancestor:{depth}:{name}", file)

    collect(folder, "")
    if provider:
        for directory in sorted(set(_literal_projects(folder)) - {folder.resolve()}):
            try:
                relative = os.path.relpath(directory, folder)
            except ValueError:  # Windows drive boundary.
                relative = directory.as_posix()
            collect(directory, f"project:{relative}:")
    return digest.hexdigest()[:20]


@contextmanager
def _build_lock(out: Path):
    # Keep one lock identity even when a compiler exits without publishing.
    lock_path = out.with_name(out.name + ".lock")
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            deadline = time.monotonic() + 620
            while True:
                lock.seek(0)
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    if time.monotonic() >= deadline:
                        raise BError("E_IMPORT", f"Timed out waiting for .NET build {out.name}") from error
                    time.sleep(0.1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


def _build(project: Path, out: Path, *, provider=False) -> None:
    required = [project.stem + ".dll"]
    if not provider:
        required += [project.stem + ".deps.json", project.stem + ".runtimeconfig.json"]

    def complete(folder):
        return all((folder / name).is_file() for name in required)

    if complete(out):
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    with _build_lock(out):
        if complete(out):
            return
        if out.exists() or out.is_symlink():
            raise BError("E_IMPORT", f"Incomplete .NET cache at {out}; choose a fresh B_CACHE_DIR")
        options = ["--force", "-p:CopyLocalLockFileAssemblies=true"] if provider else []
        # MSBuild can publish a DLL before its dependency and runtime files.
        # Build privately, then publish the whole folder, never a partial DLL.
        with tempfile.TemporaryDirectory(prefix=".build-", dir=out.parent) as tmp:
            stage = Path(tmp)
            done = subprocess.run(
                [_dotnet(), "build", str(project), "-c", "Release", "-o", str(stage), "--nologo", "-v", "q", *options],
                capture_output=True, text=True, timeout=600, env=_env(),
            )
            if done.returncode:
                raise BError("E_IMPORT", f"Could not build {project.name}: {(done.stdout + done.stderr)[-1500:]}")
            if not complete(stage):
                raise BError("E_IMPORT", f"Incomplete .NET output for {project.name}")
            stage.rename(out)


def _host() -> Path:
    out = _CACHE / ("host-" + _digest(_HOST_PROJECT.parent))
    _build(_HOST_PROJECT, out)
    return out / "B.CsHost.dll"


def resolve(path: str) -> Path:
    if not path.startswith(("./", "../", "/")):
        raise BError("E_IMPORT", f"cs:{path}: only local C# projects are supported, written as a path such as ./{path}")
    base = Path(os.environ.get("B_PROGRAM_DIR") or os.getcwd())
    target = (base / path).resolve()
    projects = list(target.glob("*.csproj")) if target.is_dir() else []
    if len(projects) != 1:
        raise BError("E_IMPORT", f"C# project {path} must be a directory with exactly one .csproj")
    return projects[0]


def assembly(path: str) -> Path:
    project = resolve(path)
    out = _CACHE / f"provider-{project.stem}-{_digest(project.parent, provider=True)}"
    _build(project, out, provider=True)
    return out / f"{project.stem}.dll"


_described: dict[str, dict[str, CsFunction]] = {}


def describe(path: str) -> dict[str, CsFunction]:
    dll = assembly(path)
    if str(dll) in _described:
        return _described[str(dll)]
    done = subprocess.run([_dotnet(), str(_host()), "--describe", str(dll)], capture_output=True, text=True,
                          timeout=120, env=_env())
    if done.returncode:
        raise BError("E_IMPORT", f"C# project {path} could not be read: {done.stderr.strip()[-500:]}")
    functions = {}
    for f in json.loads(done.stdout)["functions"]:
        name = f"{f['type']}.{f['name']}"
        params = tuple(parse_descriptor(p) for p in f["params"])
        required = f.get("required", len(params))
        functions[name] = CsFunction(name, Signature(params, parse_descriptor(f["result"]),
                                                     None if required == len(params) else required))
    _described[str(dll)] = functions
    return functions


class _CsProcess:
    def __init__(self, dll: Path):
        self.proc = subprocess.Popen([_dotnet(), str(_host()), str(dll)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1, env=_env())
        self.lock = threading.Lock()

    def call(self, label: str, typ: str, method: str, args):
        from .runtime import BBoundaryError, ForeignError
        with self.lock:
            if self.proc.poll() is not None:
                raise BBoundaryError(f"C# host for {label} has exited")
            try:
                self.proc.stdin.write(json.dumps({"type": typ, "method": method, "args": list(args)}, allow_nan=False) + "\n")
                self.proc.stdin.flush()
                reply = json.loads(self.proc.stdout.readline())
            except (OSError, ValueError, TypeError) as exc:
                raise BBoundaryError(f"C# bridge failed: {exc}") from exc
        if not reply.get("ok"):
            raise ForeignError(f"C# {label}.{typ}.{method}: {reply.get('error')}")
        return reply.get("value")


class _CsMember:
    def __init__(self, module: "CsModule", path: str):
        self._module, self._path = module, path

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return _CsMember(self._module, f"{self._path}.{name}")

    def __call__(self, *args):
        typ, sep, method = self._path.rpartition(".")
        if not sep:
            raise TypeError("C# imports must call a named static method")
        return self._module._session().call(self._module._path, typ, method, args)


class CsModule:
    def __init__(self, path: str):
        self._path = path
        self._process: _CsProcess | None = None

    def _session(self) -> _CsProcess:
        if self._process is None:
            self._process = _CsProcess(assembly(self._path))
        return self._process

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return _CsMember(self, name)


def cs_module(path: str) -> CsModule:
    return CsModule(path)
