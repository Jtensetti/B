"""Freeze a checked Python lowering and its dependencies in a native onedir bundle."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from . import editions
from .types import BError


def snapshot(source: Path, bir: Path, stage: Path, modules: list[str]) -> tuple[str, list[str]]:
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
    with editions.reader(edition) as runtime, tempfile.TemporaryDirectory(prefix='bpack-python-') as tmp:
        build = Path(tmp)
        if uses_node:
            # Preserve the edition's B runtime and use the relocatable Node transport
            # only for wire protocols implemented by the bundled worker.
            host = runtime / 'b_lang/node_host.cjs'
            if not host.is_file() or host.read_bytes() != Path(__file__).with_name('node_host.cjs').read_bytes():
                raise BError('E_BPACK_HOST', f'No sealed Node transport for edition {edition}')
            shutil.copyfile(Path(__file__).with_name('jsruntime.py'), runtime / 'b_lang/jsruntime.py')
            code = ("import sys\nfrom pathlib import Path\nfrom b_lang import jsruntime\n"
                    "jsruntime._sealed_root = Path(sys.executable).resolve().parent.parent\n" + code)
        script = build / 'bhost.py'
        script.write_text(code, encoding='utf-8')
        # Hooks run in separate interpreters. Both hook discovery and modulegraph
        # must see the provider next to the B client and the selected B runtime.
        paths = [str(runtime), str(source.resolve().parent)]
        env = os.environ.copy()
        env['PYTHONPATH'] = os.pathsep.join(paths + ([env['PYTHONPATH']] if env.get('PYTHONPATH') else []))
        command = [sys.executable, '-m', 'PyInstaller', '--onedir', '--noupx', '--noconfirm',
                   '--log-level', 'WARN', '--paths', os.pathsep.join(paths)]
        for name in names:
            command.extend(['--hidden-import', name])
        for top in sorted({name.split('.')[0] for name in names}):
            command.extend(['--collect-data', top])
        result = subprocess.run([*command, str(script)], cwd=build, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
        missing = [line for line in result.stdout.splitlines()
                   if 'Hidden import' in line and 'not found' in line and any(f"Hidden import {n!r} not found" in line for n in names)]
        if result.returncode or missing:
            raise BError('E_BPACK_HOST', 'Could not freeze Python dependencies: ' +
                         ('\n'.join(missing) or result.stdout[-3000:]))
        dist = build / 'dist/bhost'
        for path in dist.rglob('*'):
            if path.is_symlink() and (not path.resolve().is_relative_to(dist) or not path.resolve().is_file()):
                raise BError('E_BPACK_HOST', f'Unsupported Python bundle link: {path.relative_to(dist)}')
        shutil.copytree(dist, stage / 'python')
    return 'python/bhost' + ('.exe' if os.name == 'nt' else ''), []
