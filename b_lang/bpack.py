"""Seal checked BIR and its local runtime payload into a content-addressed ZIP."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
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
    """Recognize loadable images independently of the companion-file budget."""
    # One full extraction buffer. This also covers medium shared libraries
    # in applications with many independently loaded extensions.
    if size < 128 * 1024:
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


def _store_fast_start_companions(stage):
    """Bound the extra bytes of skipping compression on a runtime-heavy tree."""
    # A size can represent several distinct images or many aliases of one blob.
    # Count it once for a lower bound. Conversely count every non-image path
    # against the budget, even if it is later deduplicated.
    images = set()
    other = 0
    for path in _files(stage):
        size = path.stat().st_size
        if size >= 128 << 10:
            with path.open("rb") as src:
                if _native_image(src, size):
                    images.add(size)
                    continue
        other += size
    return bool(images) and other * 20 <= sum(images)


def _small_window(sink, codec):
    # ZipFile owns framing, lengths and CRC. Its method-93 writer has no public
    # advanced-options argument. Require an adjustable standard encoder for this profile.
    if not isinstance(getattr(sink, "_compressor", None), codec.ZstdCompressor):
        raise BError("E_BPACK", "This ZIP writer cannot set a Zstandard window size.")
    try:
        sink._compressor = codec.ZstdCompressor(options={
            codec.CompressionParameter.compression_level: 15,
            codec.CompressionParameter.window_log: 19,
        })
    except AttributeError as exc:
        raise BError("E_BPACK", "This ZIP writer cannot set a Zstandard window size.") from exc


def _archive(stage, output, edition, target, requirements, storage="fast-start", *, before_publish=None):
    # Compare resolved children to the same spelling of the staging root.
    # macOS temp aliases and Windows short paths can differ from their real name.
    stage = stage.resolve(strict=True)
    use_zstd = storage in ("zstd", "zstd-small-window")
    if use_zstd:
        try:
            from zipfile import ZIP_ZSTANDARD
            from compression import zstd  # Verify the optional native codec is installed.
        except ImportError as exc:
            raise BError("E_BPACK", "Writing a Zstandard ZIP requires Python 3.14+ with its zstd module.") from exc
    store_all = storage == "fast-start" and _store_fast_start_companions(stage)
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
                        if use_zstd:
                            info.compress_type = ZIP_ZSTANDARD
                            info.compress_level = 3
                        elif storage == "fast-start" and (store_all or _native_image(src, before.st_size)):
                            info.compress_type = ZIP_STORED
                        with archive.open(info, "w") as sink:
                            if storage == "zstd-small-window":
                                _small_window(sink, zstd)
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
        if before_publish is not None:
            before_publish()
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
          strict=False, delta=None, storage="fast-start", jvm_runtime=None, self_contained=False,
          workflow_cases=None, include_workflow_receipt=False, workflow_baseline=None,
          go_native=False, go_linked=False):
    """Build on this host. Portable pure BIR requires only bvm at its destination."""
    if storage not in ("compact", "fast-start", "zstd", "zstd-small-window"):
        raise BError("E_BPACK", f"Unknown storage mode {storage!r}")
    source = Path(source).resolve(strict=True)
    selected = editions.declared(source, edition) or editions.LIVE_EDITION
    if go_native and go_linked:
        raise BError("E_GO_LINKED", "--go-native and --go-linked are mutually exclusive")
    go_flag = "--go-linked" if go_linked else "--go-native" if go_native else None
    suffix = ".hive" if selected == "0.38" or go_flag else ".bpack"
    if self_contained:
        suffix = ".exe" if os.name == "nt" else ""
        if modules or node_modules or jvm_runtime is not None or external_requirements or storage != "fast-start":
            raise BError("E_BPACK_HOST", "Self-contained Hive requires pure Bee without external requirements")
    output = Path(output).absolute() if output is not None else source.with_suffix(suffix)
    if not self_contained and output.suffix.lower() not in (".bpack", ".hive"):
        raise BError("E_OUTPUT", "Use a .hive or .bpack filename for the sealed delivery")
    cfg = package_link.manifest_data(source)
    if go_flag:
        from . import bpack_go_native
        if (self_contained or delta is not None or modules or node_modules
                or jvm_runtime is not None or external_requirements):
            raise BError("E_GO_NATIVE", f"{go_flag} requires a hosted Hive without deltas or dependency overrides")
        bpack_go_native.check_project(selected, output, cfg, flag=go_flag)
        strict = True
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
    cases = None
    if workflow_cases is not None:
        if sys.platform not in {"linux", "darwin"} or selected != "0.39-preview" or self_contained or delta is not None:
            raise BError("E_WORKFLOW_CASES", "Ordinary workflow checks require Preview Hive on Linux or macOS without --with")
        if output.suffix.lower() != ".hive":
            raise BError("E_WORKFLOW_CASES", "Workflow checks need a .hive output")
        from .bpack_workflow import approved_digest, load_workflow, verify_archive

        workflow_cases = Path(workflow_cases).resolve(strict=True)
        inputs.append(workflow_cases)
        cases = load_workflow(workflow_cases, allow_errors=True)
    if workflow_baseline is not None:
        if cases is None:
            raise BError("E_WORKFLOW_CASES", "A workflow baseline requires workflow cases")
        previous, proof = (Path(p).resolve(strict=True) for p in workflow_baseline)
        inputs.extend((previous, proof))
        pin = approved_digest(proof, cases)
    if include_workflow_receipt and cases is None:
        raise BError("E_WORKFLOW_CASES", "A workflow receipt requires workflow cases")
    _check_outputs(output, None, inputs)
    if workflow_baseline is not None and output.exists():
        raise BError("E_OUTPUT", f"Destination already exists: {output}")

    def publish(write):
        if cases is None:
            return write(output)
        engine = Path(native.engine()).resolve(strict=True)
        _check_outputs(output, None, [engine])
        with tempfile.TemporaryDirectory(prefix=".bee-workflow-", dir=output.parent) as tmp:
            work = Path(tmp).resolve()
            if workflow_baseline is not None:
                baseline_work = work / "baseline"
                baseline_work.mkdir()
                verify_archive(engine, previous, cases, baseline_work, expected=pin)
            candidate = work / "candidate.hive"
            manifest = write(candidate)
            receipt = verify_archive(engine, candidate, cases, work)
            if workflow_baseline is None:
                os.replace(candidate, output)
            else:
                # The candidate is on the same filesystem. Never clobber a competing release.
                os.link(candidate, output)
            return {**manifest, "workflow_receipt": receipt} if include_workflow_receipt else manifest
    if lock.is_file():
        qualification.for_edition(source, json.loads(lock.read_bytes()), edition, verify=True)
    with tempfile.TemporaryDirectory(prefix="b-pack-") as tmp:
        work = Path(tmp).resolve()
        stage = work / "payload"
        stage.mkdir()
        stage_flags = [] if self_contained else ["--host-stage", str(stage)]
        if go_flag:
            stage_flags.append(go_flag)
        result = editions.invoke(source, selected, "bpack", [*flags, *stage_flags], capture=True)
        if result.returncode:
            code = "E_GO_LINKED" if go_linked else "E_GO_NATIVE" if go_native else "E_BPACK"
            raise BError(code, f"The {selected} compiler rejected {source.name}")
        compiled = json.loads(result.stdout)
        ir = compiled["bir"]
        imports = [(s["backend"], s["target"]) for s in ir["statements"] if s["op"] == "import"]
        if go_flag:
            bpack_go_native.check_imports(ir, imports, flag=go_flag)
        unsupported = sorted({backend for backend, _ in imports} - {"py", "js", "go", "rust", "cs", "rs", "net"})
        if unsupported:
            raise BError("E_BPACK_HOST", "Unavailable snapshot hosts: " + ", ".join(unsupported))
        hosted = bool(imports or modules or node_modules or jvm_runtime is not None)
        if self_contained and hosted:
            raise BError("E_BPACK_HOST", "Self-contained Hive requires pure Bee; remove hosted imports")
        options, _ = _resolve_project_options(cfg, tmpdir=work)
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
        if go_flag:
            os_name, arch = _platform()
            entry, args = bpack_go_native.snapshot(stage, ir=ir) if go_linked else bpack_go_native.snapshot(stage)
            requirements.append(f"A compatible {os_name}/{arch} system ABI")
        elif hosted:
            from . import bpack_python
            os_name, arch = _platform()
            py = sorted({path for backend, path in imports if backend == "py"} | set(modules))
            js = sorted({path for backend, path in imports if backend == "js"} | set(node_modules))
            if (stage / "hosts" / "hosts.json").exists():
                shutil.copyfile(Path(__file__).with_name("bpack_host_launch.py"), work / "bpack_host_launch.py")
                code = "from bpack_host_launch import bind_hosts as _b_bind_hosts\n_b_bind_hosts()\n" + code
            bir.with_suffix(".py").write_text(code, encoding="utf-8", newline="\n")
            entry, args = bpack_python.snapshot(source, bir, stage, py, jvm_runtime=jvm_runtime, output=output)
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
            compact = (not requirements and ir.get("language_edition") == selected
                       and bir.stat().st_size <= bpack_compact.MAX_BIR_BYTES)
            if self_contained:
                if not compact:
                    raise BError("E_BPACK", "Only compact pure Bee Hive archives can be packed as native executables")
                staged_hive = work / "program.hive"
                manifest = bpack_compact.publish(bir.read_bytes(), staged_hive, selected)
                packed = subprocess.run([engine, "pack", str(staged_hive), str(output)],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if packed.returncode:
                    raise BError("E_BPACK", packed.stderr.decode("utf-8", "replace").strip())
                return manifest
            if compact:
                return publish(lambda dest: bpack_compact.publish(bir.read_bytes(), dest, selected))
            os_name, arch, entry, args = "any", "any", "@bir", [bir.name]
        return publish(lambda dest: _archive(
            stage, dest, selected, {"os": os_name, "arch": arch, "entry": entry, "args": args},
            requirements, storage))
