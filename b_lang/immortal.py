"""Immortal backward compatibility: sealed capsules, checked adapters, and atomic upgrades.

A B program sealed today carries its exact source edition, checked BIR v2/v3
artifact, embedded library modules, and behavioral consumer contracts. When an
upstream library introduces a breaking API or behavioral change, B:
  1. Never breaks or overwrites the previously working sealed artifact.
  2. Allows attaching a pure B compatibility adapter (`[adapters]` in `b.toml`
     or `--adapter`) that maps the breaking v2 library back to the legacy
     client's exact frozen ABI and behavioral contract — with 0 bytes edited
     in the legacy client.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from time import sleep
from pathlib import Path
from typing import Any

from . import editions, native, package_link
from .types import BError


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def compile_adapter_bir(
    adapter_source: Path,
    upstream_bir: Path,
    out_bir: Path,
    *,
    upstream_alias: str = "upstream",
    edition: str = editions.LIVE_EDITION,
) -> Path:
    """Compile a pure-B compatibility adapter against a breaking upstream BIR module.

    The produced BIR v3 module embeds `upstream_bir` privately under `upstream_alias`
    and exposes the legacy client's expected ABI.
    """
    bvm = native.engine()
    with tempfile.TemporaryDirectory(prefix="b-adapter-src-") as td:
        isolated = Path(td) / adapter_source.name
        isolated.write_bytes(adapter_source.read_bytes())
        cmd = [
            bvm, "build", str(isolated),
            "--edition", edition,
            "--library", f"{upstream_alias}={upstream_bir.resolve()}",
            "--target", "bir",
            "-o", str(out_bir.resolve()),
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip() or res.stdout.decode("utf-8", "replace").strip()
        raise BError("E_ADAPTER", f"Adapter {adapter_source.name} failed to compile: {err}")
    return out_bir


def _resolve_project_options(
    cfg: dict[str, Any],
    extra_libraries: dict[str, Path] | None = None,
    extra_adapters: dict[str, Path] | None = None,
    tmpdir: Path | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Build `bvm` link options from `b.toml` plus CLI overrides, compiling any `[adapters]`."""
    libraries: dict[str, Path] = dict(cfg.get("libraries", {}))
    adapters: dict[str, Path] = dict(cfg.get("adapters", {}))
    bindings: dict[str, str] = dict(cfg.get("bindings", {}))
    examples: Path | None = cfg.get("examples")

    if extra_libraries:
        libraries.update(extra_libraries)
    if extra_adapters:
        adapters.update(extra_adapters)

    for alias in adapters.keys() - libraries.keys():
        raise BError("E_LIBRARY", f"Adapter supplied for unknown library {alias!r}")

    compiled_adapters: dict[str, str] = {}
    options: list[str] = []
    for alias in sorted(libraries):
        lib_path = libraries[alias]
        if alias in adapters:
            if tmpdir is None:
                raise BError("E_INTERNAL", "Temporary directory required to compile adapter")
            adapter_src = adapters[alias]
            adapted_out = tmpdir / f"adapted_{alias}.bir"
            compile_adapter_bir(adapter_src, lib_path, adapted_out, upstream_alias="upstream")
            lib_path = adapted_out
            compiled_adapters[alias] = str(adapter_src)
        options.extend(["--library", f"{alias}={lib_path}"])
    for name in sorted(bindings):
        options.extend(["--bind", f"{name}={bindings[name]}"])
    if examples is not None:
        options.extend(["--examples", str(examples)])
    meta = {
        "libraries": {k: str(v) for k, v in sorted(libraries.items())},
        "adapters": compiled_adapters,
        "bindings": dict(sorted(bindings.items())),
        "examples": str(examples) if examples else None,
    }
    return options, meta


def seal_program(
    source_file: Path,
    out_capsule: Path,
    *,
    edition: str | None = None,
    native_out: Path | None = None,
    extra_libraries: dict[str, Path] | None = None,
    extra_adapters: dict[str, Path] | None = None,
) -> dict[str, Any]:
    """Seal a B program into a self-contained, offline-runnable immortal capsule (.bcapsule.json).

    Optionally also packs a standalone zero-dependency native executable (`native_out`).
    """
    chosen_edition = editions.declared(source_file, edition) or editions.LIVE_EDITION
    bvm = native.engine()
    with tempfile.TemporaryDirectory(prefix="b-seal-") as td:
        tdir = Path(td)
        cfg = package_link.manifest_data(source_file)
        options, meta = _resolve_project_options(
            cfg,
            extra_libraries=extra_libraries,
            extra_adapters=extra_adapters,
            tmpdir=tdir,
        )
        bir_out = tdir / "sealed.bir"
        cmd = [bvm, "build", str(source_file), "--edition", chosen_edition, "--target", "bir", "-o", str(bir_out), *options]
        src_bytes = source_file.read_bytes()
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", "replace").strip() or res.stdout.decode("utf-8", "replace").strip()
            raise BError("E_SEAL", err)
        bir_bytes = bir_out.read_bytes()
        bir_obj = json.loads(bir_bytes.decode("utf-8"))

        inputs = [source_file, Path(bvm)]
        inputs.extend(Path(path) for path in (*meta["libraries"].values(), *meta["adapters"].values()))
        if meta["examples"]:
            inputs.append(Path(meta["examples"]))
        if cfg.get("root"):
            inputs.append(cfg["root"] / "b.toml")
        _check_outputs(out_capsule, native_out, inputs)
        if source_file.read_bytes() != src_bytes:
            raise BError("E_CAPSULE_CHANGED", "Client source changed during compilation. Retry the build.")
        capsule: dict[str, Any] = {
            "schema": "b-immortal-capsule",
            "version": 1,
            "client_file": source_file.name,
            "client_edition": chosen_edition,
            "client_sha256": sha256_bytes(src_bytes),
            "bir_sha256": sha256_bytes(bir_bytes),
            "client_source": src_bytes.decode("utf-8"),
            "project": meta,
            "bir": bir_obj,
        }
        _publish(out_capsule, capsule, bir_out, bvm, native_out)
    return {
        "status": "sealed",
        "capsule": str(out_capsule),
        "native": str(native_out) if native_out else None,
        "edition": chosen_edition,
        "client_sha256": capsule["client_sha256"],
        "bir_sha256": capsule["bir_sha256"],
        "adapters": meta["adapters"],
    }


def run_capsule(capsule_path: Path, stdin_text: str | None = None) -> tuple[int, str, str]:
    """Execute a sealed immortal capsule directly via standalone Go `bvm` (no source or external libs needed)."""
    data = json.loads(capsule_path.read_text(encoding="utf-8"))
    if data.get("schema") != "b-immortal-capsule" or data.get("version") != 1:
        raise BError("E_CAPSULE", f"Unsupported capsule format in {capsule_path}")
    bvm = native.engine()
    with tempfile.TemporaryDirectory(prefix="b-capsule-run-") as td:
        bir_file = Path(td) / "program.bir"
        bir_file.write_text(json.dumps(data["bir"], ensure_ascii=False, allow_nan=False), encoding="utf-8")
        res = subprocess.run(
            [bvm, str(bir_file)],
            input=stdin_text,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return res.returncode, res.stdout, res.stderr


def _suggest_adapter_stub(bir_obj: dict[str, Any], alias: str) -> str:
    """Generate a ready-to-edit pure B adapter stub matching the client's archived ABI for `alias`."""
    links = bir_obj.get("links", {})
    needed_members: dict[str, dict[str, Any]] = {}
    stmts_by_name = {s.get("name"): s for s in bir_obj.get("statements", []) if s.get("op") == "fn"}
    for client_fn, target in sorted(links.items()):
        if target.startswith(f"{alias}."):
            member = target.split(".", 1)[1]
            if client_fn in stmts_by_name:
                needed_members[member] = stmts_by_name[client_fn]
    if not needed_members:
        return f"// Adapter stub for library '{alias}': re-export required functions calling upstream.<fn>(...)\n"
    lines = []
    for member, fn_stmt in needed_members.items():
        params = fn_stmt.get("parameters", [])
        api = fn_stmt.get("api_types")
        if api and len(api) == len(params) + 1:
            ret_t = api[0]
            ptypes = api[1:]
        else:
            ret_t = fn_stmt.get("type", "Any")
            ptypes = [p.get("type", "Any") for p in params]
        param_sig = ", ".join(f"{p['name']}: {t}" for p, t in zip(params, ptypes))
        call_args = ", ".join(p["name"] for p in params)
        lines.append(f"fn {member}({param_sig}) -> {ret_t} pure = upstream.{member}({call_args})")
    return "\n".join(lines) + "\n"


def upgrade_capsule(
    capsule_path: Path,
    library_alias: str,
    candidate_bir: Path,
    *,
    adapter_source: Path | None = None,
    native_out: Path | None = None,
) -> dict[str, Any]:
    """Atomically upgrade a sealed capsule to `candidate_bir` (with optional compatibility `adapter_source`).

    If ABI or archived behavioral contracts fail, the sealed capsule and existing
    native executable are left 100% untouched, and an exact diagnostic + adapter
    stub are returned.
    """
    original = capsule_path.read_bytes()
    capsule = json.loads(original)
    if capsule.get("schema") != "b-immortal-capsule" or capsule.get("version") != 1:
        raise BError("E_CAPSULE", f"Unsupported capsule format in {capsule_path}")
    bvm = native.engine()
    old_bir = capsule["bir"]
    if library_alias not in old_bir.get("modules", {}):
        return {
            "status": "preserved", "upgraded": False, "library": library_alias,
            "diagnostic": f"E_LIBRARY: no embedded library named {library_alias!r} in this capsule",
        }
    inputs = [candidate_bir, Path(bvm)]
    if adapter_source is not None:
        inputs.append(adapter_source)
    _check_outputs(capsule_path, native_out, inputs)
    if native_out is not None and native_out.is_file():
        source_bytes = capsule["client_source"].encode("utf-8")
        if native_out.stat().st_size == len(source_bytes) and native_out.read_bytes() == source_bytes:
            raise BError("E_OUTPUT", f"Native output {native_out} contains the archived client source")
    with tempfile.TemporaryDirectory(prefix="b-upgrade-") as td:
        tdir = Path(td)
        old_bir_file = tdir / "old.bir"
        old_bir_file.write_text(json.dumps(old_bir, ensure_ascii=False, allow_nan=False), encoding="utf-8")

        link_bir = candidate_bir
        if adapter_source is not None:
            adapted = tdir / f"adapted_{library_alias}.bir"
            try:
                compile_adapter_bir(adapter_source, candidate_bir, adapted, upstream_alias="upstream")
            except BError as exc:
                return {
                    "status": "preserved",
                    "upgraded": False,
                    "library": library_alias,
                    "candidate": str(candidate_bir),
                    "adapter": str(adapter_source),
                    "diagnostic": str(exc),
                    "suggested_adapter": _suggest_adapter_stub(old_bir, library_alias),
                }
            link_bir = adapted

        new_bir_file = tdir / "upgraded.bir"
        cmd = [
            bvm, "build", str(old_bir_file),
            "--library", f"{library_alias}={link_bir}",
            "--target", "bir",
            "-o", str(new_bir_file),
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode != 0:
            diag = res.stderr.decode("utf-8", "replace").strip() or res.stdout.decode("utf-8", "replace").strip()
            return {
                "status": "preserved",
                "upgraded": False,
                "library": library_alias,
                "candidate": str(candidate_bir),
                "adapter": str(adapter_source) if adapter_source else None,
                "diagnostic": diag,
                "suggested_adapter": _suggest_adapter_stub(old_bir, library_alias),
            }

        new_bir_bytes = new_bir_file.read_bytes()
        capsule["bir"] = json.loads(new_bir_bytes.decode("utf-8"))
        capsule["bir_sha256"] = sha256_bytes(new_bir_bytes)
        proj = capsule.setdefault("project", {})
        proj.setdefault("libraries", {})[library_alias] = str(candidate_bir)
        if adapter_source is not None:
            proj.setdefault("adapters", {})[library_alias] = str(adapter_source)
        else:
            proj.get("adapters", {}).pop(library_alias, None)
        try:
            _publish(capsule_path, capsule, new_bir_file, bvm, native_out, expected=original)
        except (BError, OSError) as exc:
            if isinstance(exc, OSError) and (not capsule_path.is_file() or capsule_path.read_bytes() != original):
                raise BError("E_PUBLICATION", f"Could not confirm rollback of {capsule_path}: {exc}") from exc
            return {
                "status": "preserved", "upgraded": False, "library": library_alias,
                "diagnostic": str(exc),
            }
        return {
            "status": "upgraded",
            "upgraded": True,
            "library": library_alias,
            "candidate": str(candidate_bir),
            "adapter": str(adapter_source) if adapter_source else None,
            "bir_sha256": capsule["bir_sha256"],
            "client_bytes_changed": 0,
        }


def _check_outputs(capsule: Path, binary: Path | None, inputs: list[Path]) -> None:
    outputs = [capsule] if binary is None else [capsule, binary]
    protected = [*inputs, capsule.with_name(capsule.name + ".lock")]
    for dest in outputs:
        for path in protected:
            if path.resolve() == dest.resolve() or (path.exists() and dest.exists() and path.samefile(dest)):
                raise BError("E_OUTPUT", f"Output {dest} overlaps {path}")
        if dest.exists() and not dest.is_file():
            raise BError("E_OUTPUT", f"Expected a file at {dest}")
        protected.append(dest)


@contextmanager
def _publication_lock(capsule: Path):
    # This file's identity must survive os.replace(capsule) and queued writers.
    lock_path = capsule.with_name(capsule.name + ".lock")
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


_WINDOWS = os.name == "nt"
_NATIVE_REPLACE_DELAYS = (0.01, 0.02, 0.04, 0.08, 0.16)


def _replace_native(staged: Path, binary: Path) -> None:
    """Retry a brief Windows file hold without removing the current executable."""
    delays = iter(_NATIVE_REPLACE_DELAYS if _WINDOWS else ())
    while True:
        try:
            os.replace(staged, binary)
        except OSError as exc:
            # Access denied can also be permanent; never make it a success
            # unless the same staged file actually replaces the destination.
            if getattr(exc, "winerror", None) not in {5, 32, 33}:
                raise
            delay = next(delays, None)
            if delay is None:
                raise
            sleep(delay)
        else:
            return


def _publish(path: Path, capsule: dict[str, Any], bir: Path, bvm: str, binary: Path | None,
             *, expected: bytes | None = None) -> None:
    """Stage both outputs before replacing either. Detect concurrent upgrades at commit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as staging:
        here = Path(staging.enter_context(tempfile.TemporaryDirectory(prefix=".b-seal-", dir=path.parent)))
        staged = here / "capsule.json"
        staged.write_text(json.dumps(capsule, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                          encoding="utf-8", newline="\n")
        if binary is not None:
            bindir = Path(staging.enter_context(tempfile.TemporaryDirectory(prefix=".b-pack-", dir=binary.parent)))
            staged_binary = bindir / "program"
            packed = subprocess.run([bvm, "pack", str(bir), str(staged_binary)], capture_output=True)
            if packed.returncode:
                raise BError("E_PACK", packed.stderr.decode("utf-8", "replace").strip())
        with _publication_lock(path):
            if expected is not None and (not path.exists() or path.read_bytes() != expected):
                raise BError("E_CAPSULE_CHANGED", "Capsule changed during verification. Retry against its current revision.")
            previous = here / "previous"
            if path.exists():
                shutil.copymode(path, staged)
                if binary is not None:
                    shutil.copy2(path, previous)
            else:
                staged.chmod(0o600)
            os.replace(staged, path)
            if binary is not None:
                try:
                    _replace_native(staged_binary, binary)
                except BaseException:
                    if previous.exists():
                        os.replace(previous, path)
                    else:
                        path.unlink()
                    raise
