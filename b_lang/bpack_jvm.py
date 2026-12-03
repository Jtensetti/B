"""Copy an explicit Java runtime and selected provider assets into a Hive."""
import importlib.util
import json
import platform
from pathlib import Path
import shutil
import sys

from .jvm import _asset, _jar
from .types import BError


def snapshot(source, modules, stage, runtime, output):
    projects = set()
    for module in modules:
        parts = module.split(".")
        if all(part.isidentifier() for part in parts):
            projects.update(".".join(parts[:n]) for n in range(1, len(parts) + 1))
    markers = {}
    for module in sorted(projects):
        folder = source.parent.joinpath(*module.split("."))
        marker = folder / "_bee_jvm.json"
        if marker.is_file():
            if marker.is_symlink() or not folder.resolve().is_relative_to(source.parent):
                raise BError("E_JVM", "The JVM provider must be inside the Bee project")
            markers[module] = marker
    if not markers:
        if runtime is not None:
            raise BError("E_JVM", "--jvm-runtime requires a project provider created by b bind-jvm")
        return
    if runtime is None:
        raise BError("E_JVM", "Pass --jvm-runtime with the JRE directory to pin it in Hive")
    if importlib.util.find_spec("jpype") is None:
        raise BError("E_JVM", "Install b-language[jvm] to seal JVM providers")
    if not sys.platform.startswith("linux"):
        raise BError("E_JVM", "Pinned JVM Hive builds currently require Linux")
    runtime = Path(runtime).resolve(strict=True)
    if output.resolve().is_relative_to(runtime):
        raise BError("E_JVM", "Hive output must not overwrite the supplied Java runtime")
    if not all((runtime / name).is_file() for name in ("release", "lib/modules", "lib/server/libjvm.so")) or not (runtime / "legal").is_dir():
        raise BError("E_JVM", "Expected a complete Linux JRE with its legal files")
    machine = {"x86_64": 62, "aarch64": 183}.get(platform.machine())
    with (runtime / "lib/server/libjvm.so").open("rb") as lib:
        header = lib.read(20)
    if (machine is None or header[:6] != b"\x7fELF\x02\x01"
            or int.from_bytes(header[18:20], "little") != machine):
        raise BError("E_JVM", "The Java runtime must match this Linux machine's architecture")
    from .bpack import _files
    root = stage / "jvm"
    for path in _files(runtime):
        dest = root / "runtime" / path.relative_to(runtime)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    for module, marker in markers.items():
        spec = json.loads(marker.read_text(encoding="utf-8"))
        folder = marker.parent / "jvm_assets"
        if not folder.resolve().is_relative_to(marker.parent.resolve()):
            raise BError("E_JVM", "The JVM assets must be inside their provider package")
        paths = [_jar(folder, name) for name in spec["jars"]]
        paths += [_asset(folder, name) for name in spec["licenses"]]
        dest = root / "providers" / module
        dest.mkdir(parents=True)
        for path in paths:
            if output.resolve() == path.resolve():
                raise BError("E_JVM", "Hive output must not overwrite JVM assets")
            shutil.copyfile(path, dest / path.name)
