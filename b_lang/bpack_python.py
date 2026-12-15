"""Freeze a checked Python lowering and its dependencies in a native onedir bundle."""
from copy import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
from textwrap import indent
from zipfile import BadZipFile, ZipFile

from . import editions
from .types import BError


# All published Node backends from 0.12 through 0.37 share this launch code.
# Match it exactly. Argument/result adaptation outside it belongs to its edition.
_HISTORICAL_NODE_LAUNCH = '''        executable = shutil.which("node")
        if not executable:
            raise BBoundaryError("Node.js is required to execute js: imports")
        anchor = Path(source_file).resolve() if source_file else Path.cwd() / "__b_program__.bee"
        host = Path(__file__).with_name("node_host.cjs")
        self._proc = subprocess.Popen([executable, str(host), str(anchor)], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
'''


def _bind_archived_node(runtime, edition):
    package = runtime / "b_lang"
    adapter = package / "jsruntime.py"
    host = package / "node_host.cjs"
    if not adapter.is_file() or not host.is_file():
        raise BError("E_BPACK_HOST", f"No Node transport for edition {edition}")
    archived = adapter.read_text(encoding="utf-8")
    if archived.count(_HISTORICAL_NODE_LAUNCH) != 1:
        raise BError("E_BPACK_HOST", f"No sealed Node transport for edition {edition}")
    launch = ("        import sys\n"
              "        from .bpack_node_launch import open_sealed_worker\n"
              "        self._proc = open_sealed_worker(Path(sys.executable).resolve().parent.parent)\n")
    adapter.write_text(archived.replace(_HISTORICAL_NODE_LAUNCH, launch), encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("bpack_node_launch.py"), package / "bpack_node_launch.py")


def _stable_base_library(path: Path) -> None:
    """Give PyInstaller's generated startup ZIP a stable member order."""
    if not path.is_file() or path.is_symlink():
        return
    temp = None
    try:
        with ZipFile(path) as original:
            files = original.infolist()
            names = [entry.filename for entry in files]
            # With duplicate names, ordering could change how an import resolves.
            if names == sorted(names) or len(set(names)) != len(names):
                return
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                with ZipFile(out, "w") as archive:
                    archive.comment = original.comment
                    for entry in sorted(files, key=lambda member: member.filename):
                        with original.open(entry) as reader, archive.open(copy(entry), "w") as writer:
                            shutil.copyfileobj(reader, writer)
        temp.chmod(stat.S_IMODE(path.stat().st_mode))
        temp.replace(path)
    except BadZipFile as error:
        raise BError('E_BPACK_HOST', f'Could not read Python startup archive: {error}') from error
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _host_script(code: str, edition: str) -> str:
    """Keep Preview's expected Bee failures out of PyInstaller's crash handler."""
    if edition != "0.39-preview":
        return code
    # The lowering emits a Python module, starting with its imports. Leave
    # those imports visible to PyInstaller and preserve module-level scope.
    # ForeignError is a BBoundaryError. Unexpected host exceptions propagate.
    return (
        "import b_lang.runtime as _b_host_runtime\n"
        "from builtins import SystemExit as _b_host_exit\n"
        "try:\n"
        + indent(code, "    ")
        + "\nexcept (_b_host_runtime.BBoundaryError, _b_host_runtime.BContractError,\n"
          "        _b_host_runtime.BAssertionError, _b_host_runtime.BExampleError) as _b_host_fault:\n"
          "    raise _b_host_exit(f'B run: {_b_host_fault}') from None\n"
    )


def snapshot(source: Path, bir: Path, stage: Path, modules: list[str], *,
             jvm_runtime=None, output=None) -> tuple[str, list[str]]:
    """The caller supplies program.py emitted alongside program.bir by the same reader."""
    if getattr(sys, 'frozen', False) or importlib.util.find_spec('PyInstaller') is None:
        raise BError('E_BPACK_HOST', 'Seal this program in its Python environment with b-language[bpack] installed')
    artifact = json.loads(bir.read_bytes())
    imports = [s for s in artifact['statements'] if s['op'] == 'import']
    names = sorted(set(modules).union(s['target'] for s in imports if s['backend'] == 'py'))
    for name in names:
        if not all(part.isidentifier() for part in name.split('.')):
            raise BError('E_BPACK_HOST', f'Invalid Python import name {name!r}')
    uses_node = any(s['backend'] == 'js' for s in imports)
    code = bir.with_suffix('.py').read_text(encoding='utf-8')
    edition = artifact['language_edition']
    with editions.host_reader(edition) as runtime, tempfile.TemporaryDirectory(prefix='bpack-python-') as tmp:
        build = Path(tmp)
        if uses_node:
            _bind_archived_node(runtime, edition)
        script = build / 'bhost.py'
        script.write_text(_host_script(code, edition), encoding='utf-8')
        # Hooks run in separate interpreters. Both hook discovery and modulegraph
        # must see the provider next to the B client and the selected B runtime.
        paths = [str(runtime), str(bir.resolve().parent), str(source.resolve().parent)]
        env = os.environ.copy()
        env['PYTHONPATH'] = os.pathsep.join(paths + ([env['PYTHONPATH']] if env.get('PYTHONPATH') else []))
        spec = build / 'bpack.spec'
        shutil.copyfile(Path(__file__).with_name('bpack.spec'), spec)
        tables = []
        for backend in sorted({s['backend'] for s in imports} & {'go', 'rs', 'net'}):
            table = runtime / 'b_lang' / (backend + '-signatures.json')
            if table.is_file():
                tables.append(str(table))
        config = {'paths': paths, 'project': str(source.resolve().parent), 'modules': names, 'tables': tables}
        (build / 'snapshot.json').write_text(json.dumps(config), encoding='utf-8')
        result = subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--log-level', 'WARN', str(spec)],
                                cwd=build, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors='replace')
        missing = [line for line in result.stdout.splitlines()
                   if 'Hidden import' in line and 'not found' in line and any(f"Hidden import {n!r} not found" in line for n in names)]
        if result.returncode or missing:
            raise BError('E_BPACK_HOST', 'Could not freeze Python dependencies: ' +
                         ('\n'.join(missing) or result.stdout[-3000:]))
        from . import bpack_jvm
        providers = json.loads((build / 'jvm-providers.json').read_text(encoding='utf-8'))
        bpack_jvm.snapshot(source, providers, stage, jvm_runtime, output)
        dist = (build / 'dist/bhost').resolve()
        _stable_base_library(dist / '_internal/base_library.zip')
        # Keep relative framework and shared-object aliases until the archive writer
        # validates, traverses and deduplicates them. Some packagers emit absolute
        # links within the bundle; make these relative before relocating it.
        for path in dist.rglob('*'):
            if path.is_symlink() and path.readlink().is_absolute():
                target = path.resolve(strict=True)
                if not target.is_relative_to(dist):
                    raise BError('E_BPACK_HOST', f'Python bundle link leaves payload: {path.relative_to(dist)}')
                path.unlink()
                path.symlink_to(os.path.relpath(target, path.parent), target_is_directory=target.is_dir())
        shutil.move(dist, stage / 'python')
    return 'python/bhost' + ('.exe' if os.name == 'nt' else ''), []
