"""Seal checked BIR and its local runtime payload into a content-addressed ZIP."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import tempfile
from textwrap import indent
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import editions, native, package_link, qualification
from .immortal import _check_outputs, _resolve_project_options
from .types import BError


def _json(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _files(root):
    # PyInstaller can emit framework directory aliases on macOS and file
    # symlinks on Unix. Represent them as ordinary files sharing ZIP blobs.
    def visit(folder, parents):
        for path in sorted(folder.iterdir()):
            actual = path.resolve(strict=True)
            if not actual.is_relative_to(root) or actual in parents:
                raise BError("E_BPACK", f"Snapshot link leaves or cycles within its staging tree: {path}")
            if actual.is_dir():
                yield from visit(path, parents | {actual})
            elif actual.is_file():
                yield path
            else:
                raise BError("E_BPACK", f"Cannot snapshot special file {path}")

    yield from visit(root, {root})


def _member(name, size):
    info = ZipInfo(name)  # fixed epoch, independent of source file dates
    info.compress_type = ZIP_DEFLATED
    info.file_size = size
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    info.create_system = 3
    return info


def _archive(stage, output, edition, target, requirements):
    records = []
    written = set()
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        with ZipFile(pending, "w") as archive:
            for path in _files(stage):
                rel = path.relative_to(stage).as_posix()
                with path.open("rb") as src:
                    before = os.fstat(src.fileno())
                    digest = hashlib.file_digest(src, "sha256").hexdigest()
                    if digest not in written:
                        src.seek(0)
                        info = _member("blobs/" + digest, before.st_size)
                        with archive.open(info, "w") as sink:
                            shutil.copyfileobj(src, sink, 1024 * 1024)
                        written.add(digest)
                    after = os.fstat(src.fileno())
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise BError("E_BPACK", f"File changed while being sealed: {rel}")
                records.append({"path": rel, "size": before.st_size, "sha256": digest,
                                "executable": bool(before.st_mode & 0o111) or rel == target["entry"]})
            manifest = {"format": "bpack", "version": 1, "edition": edition,
                        "targets": [{**target, "files": records}],
                        "external_requirements": sorted(set(requirements))}
            data = _json(manifest)
            archive.writestr(_member("bpack.json", len(data)), data)
        os.replace(pending, output)
    finally:
        pending.unlink(missing_ok=True)
    return manifest


def _platform():
    os_name = platform.system().lower()
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "x64": "amd64", "aarch64": "arm64", "i386": "386",
            "i686": "386", "armv7l": "arm", "ppc64el": "ppc64le"}.get(machine, machine)
    if os_name not in {"linux", "windows", "darwin"}:
        raise BError("E_BPACK", f"No hosted runtime snapshotter for {os_name}/{arch}")
    return os_name, arch


def build(source, output, edition=None, *, modules=(), node_modules=(), external_requirements=(),
          strict=False, delta=None):
    """Build on this host. Portable pure BIR requires only bvm at its destination."""
    source = Path(source).resolve(strict=True)
    output = Path(output).absolute() if output is not None else source.with_suffix(".bpack")
    if output.suffix.lower() != ".bpack":
        raise BError("E_OUTPUT", "Use a .bpack filename for the sealed delivery")
    selected = editions.declared(source, edition) or editions.LIVE_EDITION
    cfg = package_link.manifest_data(source)
    lock = qualification.sidecar(source)
    inputs = [source, lock, *cfg.get("libraries", {}).values(), *cfg.get("adapters", {}).values()]
    if cfg:
        inputs.append(cfg["root"] / "b.toml")
    if cfg.get("examples"):
        inputs.append(cfg["examples"])
    flags = ["--strict"] if strict else []
    if delta is not None:
        delta = Path(delta).resolve(strict=True)
        flags += ["--with", str(delta)]
        inputs.append(delta)
    if cfg.get("bindings"):
        flags += ["--bindings", json.dumps(list(cfg["bindings"]))]
    _check_outputs(output, None, inputs)
    if lock.is_file():
        qualification.for_edition(source, json.loads(lock.read_bytes()), edition, verify=True)
    with tempfile.TemporaryDirectory(prefix="b-pack-") as tmp:
        work = Path(tmp).resolve()
        stage = work / "payload"
        stage.mkdir()
        result = editions.invoke(source, selected, "bpack", flags, capture=True)
        if result.returncode:
            raise BError("E_BPACK", f"The {selected} compiler rejected {source.name}")
        compiled = json.loads(result.stdout)
        ir = compiled["bir"]
        imports = [(s["backend"], s["target"]) for s in ir["statements"] if s["op"] == "import"]
        unsupported = sorted({backend for backend, _ in imports} - {"py", "js"})
        if unsupported:
            raise BError("E_BPACK_HOST", "Unavailable snapshot hosts: " + ", ".join(unsupported))
        options, _ = _resolve_project_options(cfg, tmpdir=work)
        hosted = bool(imports or modules or node_modules)
        code = compiled["python"]
        if options and hosted:
            interfaces = package_link.host_interfaces(ir, options)
            (stage / "interfaces.bir").write_bytes(_json(interfaces))
            engine = Path(native.engine())
            _check_outputs(output, None, [engine])
            binary = "bvm.exe" if os.name == "nt" else "bvm"
            shutil.copy2(engine, stage / binary)
            shutil.copyfile(Path(__file__).with_name("bpack_link.py"), work / "bpack_link.py")
            code = ("import sys\nfrom pathlib import Path\nfrom bpack_link import library_calls\n"
                    "_b_pack_root = Path(sys.executable).resolve().parent.parent\n"
                    f"with library_calls(_b_pack_root / {binary!r}, _b_pack_root / 'interfaces.bir') as _b_link_call:\n"
                    + indent(code, "    ") + "\n")
        elif options:
            ir = package_link.link(ir, options)
        bir = work / "program.bir"
        bir.write_bytes(_json(ir) + b"\n")
        shutil.copyfile(bir, stage / bir.name)
        requirements = list(external_requirements)
        if hosted:
            from . import bpack_python
            os_name, arch = _platform()
            py = sorted({path for backend, path in imports if backend == "py"} | set(modules))
            js = sorted({path for backend, path in imports if backend == "js"} | set(node_modules))
            bir.with_suffix(".py").write_text(code, encoding="utf-8", newline="\n")
            entry, args = bpack_python.snapshot(source, bir, stage, py)
            if js:
                from . import bpack_node
                bpack_node.snapshot(source, stage, js)
            requirements.append(f"A compatible {os_name}/{arch} system ABI")
        else:
            engine = native.engine(bir)
            _check_outputs(output, None, [Path(engine)])
            check = subprocess.run([engine, "check", str(bir)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if check.returncode:
                raise BError("E_BPACK", check.stderr.decode("utf-8", "replace").strip())
            os_name, arch, entry, args = "any", "any", "@bir", [bir.name]
        return _archive(stage, output, selected, {"os": os_name, "arch": arch, "entry": entry, "args": args},
                        requirements)
