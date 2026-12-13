"""Seal an installed npm dependency graph and its Node executable without contacting npm."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

from . import editions, jsmeta
from .bpack_node_launch import sealed_node_env
from .types import BError


def _error(message):
    return BError("E_BPACK_NODE", message)


def _node_executable():
    node = shutil.which("node")
    if not node:
        raise _error("Install Node.js on the sealing machine")
    # Distribution builds linked against a separate libnode, ICU, etc. cannot
    # run by just copying the launcher. Official standalone Node distributions
    # bundle these libraries while still using the target operating system ABI.
    probe = """
    const shared = Object.entries(process.config.variables).filter(([k, v]) =>
        k.startsWith('node_shared') && (v === true || v === 'true' || v === 1)).map(x => x[0]);
    console.log(JSON.stringify({version: process.version, shared,
        hooks: typeof require('node:module').registerHooks === 'function'}));
    """
    info = subprocess.run([node, "--no-global-search-paths", "-e", probe], capture_output=True,
                          text=True, env=sealed_node_env())
    if info.returncode:
        raise _error(f"Could not inspect Node executable: {info.stderr.strip()}")
    report = json.loads(info.stdout)
    if report["shared"] or not report["hooks"]:
        raise _error("Use a standalone Node distribution with module.registerHooks (Node 22.15+ or 24+)")
    return Path(node).resolve(), report["version"]


def _find_package(start, name):
    jsmeta.check_target(name)
    for base in (start, *start.parents):
        if base.name == "node_modules":
            continue
        root = base / "node_modules"
        package = root / name
        if package.exists() or package.is_symlink():
            if root.is_symlink() or any((root / p).is_symlink() for p in (name, name.split("/")[0])):
                raise _error(f"Install a regular npm tree to seal linked package {name}")
            if not (package / "package.json").is_file():
                raise _error(f"Missing package.json in {package}")
            return package
    return None


def _packages(start, names, *, allow_subpaths=False):
    pending = []
    for name in names:
        if name == jsmeta.POSIX:
            continue
        root = jsmeta.package_root(name, allow_subpaths=allow_subpaths)
        if root is None:
            raise _error(f"Invalid installed npm target {name!r}")
        pending.append((start, root, False))
        if allow_subpaths:
            # An independently installed @types package can supply the checked
            # interface. Preserve that exact package for the staged recheck,
            # without copying unrelated @types siblings.
            selected = jsmeta.preview_declaration(name, start)
            if selected and selected[0] != root:
                pending.append((start, selected[0], False))
    packages = {}
    while pending:
        parent, name, optional = pending.pop()
        package = _find_package(parent, name)
        if package is None:
            if optional:
                continue
            raise _error(f"Missing installed npm dependency {name} required from {parent}")
        if package in packages:
            continue
        meta = json.loads((package / "package.json").read_text(encoding="utf-8"))
        packages[package] = meta.get("version")
        optional_names = set(meta.get("optionalDependencies", {}))
        optional_peers = {n for n, cfg in meta.get("peerDependenciesMeta", {}).items() if cfg.get("optional")}
        peers = set(meta.get("peerDependencies", {}))
        declared = set(meta.get("dependencies", {})) | peers | optional_names
        for dep in sorted(declared):
            required = (dep in meta.get("dependencies", {}) and dep not in optional_names) or dep in peers - optional_peers
            pending.append((package, dep, not required))
    return packages


def _copy_package(source, dest):
    for directory, dirs, files in os.walk(source, onerror=_raise_walk_error):
        directory = Path(directory)
        if directory == source and "node_modules" in dirs:
            dirs.remove("node_modules")  # Each resolved dependency has its own entry.
        out = dest / directory.relative_to(source)
        out.mkdir(parents=True, exist_ok=True)
        for name in dirs + files:
            path = directory / name
            if path.is_symlink():
                raise _error(f"Package contains a symlink: {path}")
        for name in files:
            path = directory / name
            if not stat.S_ISREG(path.stat().st_mode) or path.suffix.lower() == ".node":
                raise _error(f"Unsupported special file or native npm addon: {path}")
            shutil.copy2(path, out / name)


def _raise_walk_error(err):
    raise err


def _check_locked_versions(lock, raw, installed):
    """Check versions recorded by npm lock v2/v3, not file integrity."""
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise _error(f"Cannot read npm lock {lock}: {exc}") from exc
    if not isinstance(data, dict):
        raise _error(f"Expected an object in npm lock {lock}")
    packages = data.get("packages")
    if data.get("lockfileVersion") not in (2, 3) or not isinstance(packages, dict):
        return
    for path, current in installed:
        declared = packages.get(path)
        if not isinstance(declared, dict) or declared.get("link"):
            continue
        version = declared.get("version")
        if isinstance(version, str) and version != current:
            raise _error(f"npm lock {lock} records {path} at {version}, "
                         f"but the installed version is {current!r}; reinstall from the lock before sealing")


def snapshot(source: Path, stage: Path, targets: list[str], *, edition: str | None = None) -> None:
    """Capture B's synchronous js: bridge, resolved graph, installed lock and Node."""
    executable, version = _node_executable()
    start = source.resolve().parent
    graph = _packages(start, targets, allow_subpaths=edition == "0.39-preview")
    # Mirror nested vs hoisted placement (including cycles and different
    # installed versions) without embedding absolute source-machine paths.
    roots = [parent for parent in (start, *start.parents)
             if any(p.is_relative_to(parent / "node_modules") for p in graph)]
    roots.reverse()
    dest = stage / "node"
    app = dest / "app"
    app.mkdir(parents=True)
    records = {}
    for parent in roots:
        packages = [(package, version) for package, version in sorted(graph.items())
                    if package.is_relative_to(parent / "node_modules")]
        for lock in ("npm-shrinkwrap.json", "package-lock.json"):
            path = parent / lock
            if path.is_file():
                raw = path.read_bytes()
                if edition == "0.39-preview":
                    _check_locked_versions(path, raw, ((p.relative_to(parent).as_posix(), v) for p, v in packages))
                (app / lock).write_bytes(raw)
                break
        for package, installed in packages:
            rel = package.relative_to(parent)
            _copy_package(package, app / rel)
            records[(app / rel).relative_to(dest).as_posix()] = installed
        if parent != roots[-1]:
            app = app / "project"
            app.mkdir()
    # Bpack stores files. A real anchor retains the resolution root even for
    # a program importing only a Node builtin, where there is no node_modules.
    anchor = app / "__b_program__.bee"
    anchor.touch()
    bindir = dest / "bin"
    bindir.mkdir()
    shutil.copy2(executable, bindir / ("node.exe" if os.name == "nt" else "node"))
    if edition is None:
        shutil.copy2(Path(__file__).with_name("node_host.cjs"), dest / "host.cjs")
    else:
        with editions.host_reader(edition) as runtime:
            host = runtime / "b_lang/node_host.cjs"
            if not host.is_file():
                raise _error(f"Edition {edition} has no Node worker")
            shutil.copy2(host, dest / "host.cjs")
    shutil.copy2(Path(__file__).with_name("bpack_node_guard.cjs"), dest / "guard.cjs")
    metadata = {"version": version, "anchor": anchor.relative_to(dest).as_posix(),
                "packages": records}
    (dest / "snapshot.json").write_text(json.dumps(metadata, sort_keys=True) + "\n", encoding="utf-8")
