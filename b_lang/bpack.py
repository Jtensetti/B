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
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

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


def _native_image(stream, size):
    """Recognize large loadable images so data and relocatable object files stay compressed."""
    if size < 1024 * 1024:
        return False

    def header_at(offset):
        stream.seek(offset)
        return stream.read(64)

    def macho(header):
        magic = header[:4]
        if magic in (bytes.fromhex("feedface"), bytes.fromhex("feedfacf")):
            order = "big"
        elif magic in (bytes.fromhex("cefaedfe"), bytes.fromhex("cffaedfe")):
            order = "little"
        else:
            return False
        return int.from_bytes(header[12:16], order) in (2, 6, 8)  # executable, dylib, bundle

    try:
        h = header_at(0)
        if h.startswith(b"\x7fELF") and h[4] in (1, 2) and h[5] in (1, 2):
            return int.from_bytes(h[16:18], "little" if h[5] == 1 else "big") in (2, 3)
        if h.startswith(b"MZ"):
            pe = header_at(int.from_bytes(h[60:64], "little"))
            return pe.startswith(b"PE\0\0") and bool(int.from_bytes(pe[22:24], "little") & 2)
        fat_formats = {"cafebabe": ("big", 4), "cafebabf": ("big", 8),
                       "bebafeca": ("little", 4), "bfbafeca": ("little", 8)}
        fat = fat_formats.get(h[:4].hex())
        if fat:
            order, width = fat
            offset = int.from_bytes(h[16:16 + width], order)
            return offset < size and macho(header_at(offset))
        return macho(h)
    finally:
        stream.seek(0)


def _archive(stage, output, edition, target, requirements, storage="fast-start"):
    from .bpack_deflate import copy_blob
    restarts = {}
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
                        if storage == "fast-start" and _native_image(src, before.st_size):
                            info.compress_type = ZIP_STORED
                        with archive.open(info, "w") as sink:
                            offsets = copy_blob(src, sink, before.st_size)
                            if offsets:
                                restarts[digest] = offsets
                        written.add(digest)
                    after = os.fstat(src.fileno())
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise BError("E_BPACK", f"File changed while being sealed: {rel}")
                records.append({"path": rel, "size": before.st_size, "sha256": digest,
                                "executable": bool(before.st_mode & 0o111) or rel == target["entry"]})
            manifest = {"format": "bpack", "version": 1, "edition": edition,
                        "targets": [{**target, "files": records}],
                        "external_requirements": sorted(set(requirements))}
            if restarts:
                manifest["deflate_restarts"] = restarts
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


_SEALED_HOSTS = ("go", "rust", "cs")
_HOST_MODULES = {"go": "b_lang.goadapter", "rust": "b_lang.rustadapter", "cs": "b_lang.csadapter"}

# Runs first in a packaged program that uses Go, Rust or C#. The frozen edition runtime is left untouched:
# its adapters are pointed at the hosts sealed in the package instead of building with a local toolchain.
_HOST_PRELUDE = """import atexit as _b_atexit, json as _b_json, subprocess as _b_subprocess, sys as _b_sys
from pathlib import Path as _b_Path
# Hosts exit when their input closes. Wait for them, so the package's files are
# no longer in use (Windows) when the launcher returns.
_b_children = []
class _b_Popen(_b_subprocess.Popen):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _b_children.append(self)
_b_subprocess.Popen = _b_Popen
@_b_atexit.register
def _b_finish_hosts():
    for child in _b_children:
        try:
            if child.stdin:
                child.stdin.close()
        except OSError:
            pass
    for child in _b_children:
        try:
            child.wait(timeout=10)
        except Exception:
            child.kill()
_b_hosts = _b_Path(_b_sys.executable).resolve().parent.parent / 'hosts'
_b_sealed = _b_json.loads((_b_hosts / 'hosts.json').read_text(encoding='utf-8'))
def _b_seal_hosts():
    backends = {key.split(':', 1)[0] for key in _b_sealed}
    if 'go' in backends:
        from b_lang import goadapter
        goadapter.host = lambda path: _b_hosts / _b_sealed['go:' + path][0]
    if 'rust' in backends:
        from b_lang import rustadapter
        rustadapter.host = lambda path: _b_hosts / _b_sealed['rust:' + path][0]
    if 'cs' in backends:
        import subprocess, threading
        from b_lang import csadapter
        csadapter.assembly = lambda path: _b_hosts / _b_sealed['cs:' + path][1]
        def _start(self, dll):
            command = [str(_b_hosts / entry[0]) for key, entry in _b_sealed.items() if key.startswith('cs:')][:1]
            self.proc = subprocess.Popen(command + [str(dll)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         text=True, encoding='utf-8', bufsize=1)
            self.lock = threading.Lock()
        csadapter._CsProcess.__init__ = _start
_b_seal_hosts()
"""


def _seal_hosts(stage, imports, source):
    """Build the Go, Rust and C# hosts a program uses and copy them into the package with a manifest."""
    wanted = sorted({(backend, path) for backend, path in imports if backend in _SEALED_HOSTS})
    if not wanted:
        return False
    os.environ["B_PROGRAM_DIR"] = str(Path(source).resolve().parent)
    hosts = stage / "hosts"
    hosts.mkdir()
    manifest = {}
    for index, (backend, path) in enumerate(wanted):
        target = hosts / f"{backend}-{index}"
        target.mkdir()
        if backend in ("go", "rust"):
            from . import goadapter, rustadapter
            exe = (goadapter if backend == "go" else rustadapter).host(path)
            shutil.copy2(exe, target / exe.name)
            manifest[f"{backend}:{path}"] = [f"{target.name}/{exe.name}"]
        else:
            from . import csadapter
            dll = csadapter.assembly(path)
            shutil.copytree(dll.parent, target / "lib")
            if not (hosts / "cshost").exists():
                os_name, arch = _platform()
                rid = {"linux": "linux", "windows": "win", "darwin": "osx"}[os_name] + "-" + \
                    {"amd64": "x64", "arm64": "arm64"}[arch]
                published = subprocess.run(
                    ["dotnet", "publish", str(csadapter._HOST_PROJECT), "-c", "Release", "-r", rid,
                     "--self-contained", "true", "-o", str(hosts / "cshost"), "--nologo", "-v", "q"],
                    capture_output=True, text=True, timeout=900)
                if published.returncode:
                    raise BError("E_BPACK_HOST", "Could not publish the C# host: " + published.stdout[-1500:])
            host_exe = "B.CsHost.exe" if os.name == "nt" else "B.CsHost"
            manifest[f"{backend}:{path}"] = [f"cshost/{host_exe}", f"{target.name}/lib/{dll.name}"]
    (hosts / "hosts.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return True


def build(source, output, edition=None, *, modules=(), node_modules=(), external_requirements=(),
          strict=False, delta=None, storage="fast-start"):
    """Build on this host. Portable pure BIR requires only bvm at its destination."""
    if storage not in ("compact", "fast-start"):
        raise BError("E_BPACK", f"Unknown storage mode {storage!r}")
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
        unsupported = sorted({backend for backend, _ in imports} - {"py", "js", *_SEALED_HOSTS})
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
            if _seal_hosts(stage, imports, source):
                code = _HOST_PRELUDE + code
                py = sorted(set(py) | {_HOST_MODULES[b] for b, _ in imports if b in _HOST_MODULES})
            bir.with_suffix(".py").write_text(code, encoding="utf-8", newline="\n")
            entry, args = bpack_python.snapshot(source, bir, stage, py)
            if js:
                from . import bpack_node
                bpack_node.snapshot(source, stage, js, edition=selected)
            requirements.append(f"A compatible {os_name}/{arch} system ABI")
        else:
            engine = native.engine(bir)
            _check_outputs(output, None, [Path(engine)])
            check = subprocess.run([engine, "check", str(bir)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if check.returncode:
                raise BError("E_BPACK", check.stderr.decode("utf-8", "replace").strip())
            from . import bpack_compact
            if (not requirements and ir.get("language_edition") == selected
                    and bir.stat().st_size <= bpack_compact.MAX_BIR_BYTES):
                return bpack_compact.publish(bir.read_bytes(), output, selected)
            os_name, arch, entry, args = "any", "any", "@bir", [bir.name]
        return _archive(stage, output, selected, {"os": os_name, "arch": arch, "entry": entry, "args": args},
                        requirements, storage)
