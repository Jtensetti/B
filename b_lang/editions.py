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
