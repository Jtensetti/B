"""Select source semantics independently of the installed tool and BIR wire version."""
import base64
from contextlib import contextmanager
import hashlib
import json
import lzma
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

from .types import BError

# Unmarked source published through B 0.33 keeps this edition on future tools.
DEFAULT_EDITION = '0.33'
# Newly emitted artifacts from the contemporary hosted and native readers.
LIVE_EDITION = '0.37'
HERE = Path(__file__).resolve().parent
READERS = HERE / 'editions'


def catalog():
    return json.loads((READERS / 'catalog.json').read_text(encoding='utf-8'))


def declared(file, explicit=None):
    """Return the explicit or manifest edition, or None for unmarked programs."""
    edition = explicit
    if edition is None:
        for directory in file.resolve().parents:
            manifest = directory / 'b.toml'
            if manifest.is_file():
                try:
                    edition = tomllib.loads(manifest.read_text(encoding='utf-8')).get('language', {}).get('edition')
                except (ValueError, UnicodeError, AttributeError) as exc:
                    raise BError('E_EDITION', f'{manifest}: {exc}') from exc
                break
    if edition is None:
        return None
    if isinstance(edition, str) and edition.endswith('.0') and edition.count('.') == 2:
        edition = edition[:-2]
    if not isinstance(edition, str) or edition not in catalog():
        raise BError('E_EDITION', f'Unknown source edition {edition!r}. Use b editions to list the bundled readers.')
    return edition


def select(file, explicit=None):
    return declared(file, explicit) or DEFAULT_EDITION


# Repairs to host tools bundled with frozen readers. They change how a reader finds
# a library on the host, never what a B program means. Each is matched exactly.
_HOST_REPAIRS = {
    # Windows absolute paths such as C:\\lib do not start with a slash.
    'b_lang/gohost/describe.go': (b'if strings.HasPrefix(target, "/") {', b'if filepath.IsAbs(target) || strings.HasPrefix(target, "/") {'),
    # Backslashes in a TOML string are escapes; Cargo reads forward slashes on Windows too.
    'b_lang/rustadapter.py': (b'path = "{target}" }}', b'path = "{target.as_posix()}" }}'),
    # Cargo names Windows executables NAME.exe.
    'b_lang/rustadapter.py#exe': (b'shutil.copy2(_CACHE / "target" / "release" / binary, exe)',
                                  b'shutil.copy2(_CACHE / "target" / "release" / (binary + (".exe" if os.name == "nt" else "")), exe)'),
}


@contextmanager
def reader(edition):
    entries = catalog()
    chain = []
    ancestor = edition
    while ancestor:
        chain.append(ancestor)
        ancestor = entries[ancestor]['parent']
    files = {}
    for name in reversed(chain):
        raw = (READERS / f'{name}.xz').read_bytes()
        if hashlib.sha256(raw).hexdigest() != entries[name]['sha256']:
            raise BError('E_EDITION', f'Damaged bundled reader for {name}')
        for path, edits in json.loads(lzma.decompress(raw)).items():
            if edits is None:
                del files[path]
            elif isinstance(edits, str):
                files[path] = edits.encode('utf-8')
            elif isinstance(edits, dict):
                files[path] = base64.b64decode(edits['base64'], validate=True)
            else:
                lines = files[path].decode('utf-8').splitlines(keepends=True)
                for start, stop, added in reversed(edits):
                    lines[start:stop] = [added]
                files[path] = ''.join(lines).encode('utf-8')
    for key, (old, new) in _HOST_REPAIRS.items():
        path = key.split('#')[0]
        if path in files and old in files[path]:
            files[path] = files[path].replace(old, new)
    with TemporaryDirectory(prefix='b-edition-') as tmp:
        root = Path(tmp)
        for name, source in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source)
        yield root


def invoke(file, edition, action, flags, *, capture=False):
    with reader(edition) as root:
        if getattr(sys, 'frozen', False):
            command = [sys.executable, '--b-edition-worker']
        else:
            command = [sys.executable, '-I', str(HERE / 'edition_worker.py')]
        return subprocess.run([*command, str(root), str(file.resolve()), edition, action, *flags],
                              stdout=subprocess.PIPE if capture else None, check=False)
