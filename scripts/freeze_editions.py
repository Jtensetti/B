"""Reproduce the offline source readers from immutable B repository commits."""
import difflib
from functools import lru_cache
import hashlib
import json
import lzma
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'b_lang' / 'editions'
# Each release uses its final source tree, including the parallel 0.20.1 line.
REVISIONS = '''
0.1 59491fd
0.2 9ede9fb
0.3 ab74237
0.4 ab6ba8a
0.5 8d3b5ec
0.6 99c9ab8
0.7 6b4b9a0
0.8 6a10c61
0.9 25c8745
0.10 162d995
0.11 e44b1ae
0.12 5082a9f
0.13 b25af0a
0.14 7af39b0
0.15 ab17aa8
0.16 716702c
0.17 e1d0abc
0.18 7ab4c6b
0.19 6a42f49
0.20 3e36676
0.21 478f403
0.22 6cac12d
0.23 e0fceed
0.24 11e19b5
0.25 9f41246
0.26 b2ebded
0.27 c92e729
0.28 3051c6d
0.29 2fe9a5c
0.30 32fed72
0.31 9e9f1c7
0.32 bc34569
0.33-claude 872ccc4
0.20.1 8a7740e 0.18
0.33 ec87a76 0.33-claude
'''


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


@lru_cache(maxsize=None)
def blob(sha):
    return git('cat-file', 'blob', sha).decode('utf-8')


def delta(old, new):
    if old is None:
        return blob(new)
    before = blob(old).splitlines(keepends=True)
    after = blob(new).splitlines(keepends=True)
    return [[i, j, ''.join(after[a:b])]
            for op, i, j, a, b in difflib.SequenceMatcher(None, before, after).get_opcodes()
            if op != 'equal']


def main():
    catalog = {}
    snapshots = {}
    previous = None
    for line in REVISIONS.strip().splitlines():
        edition, rev, *base = line.split()
        parent = base[0] if base else previous
        commit = git('rev-parse', rev).decode().strip()
        files = {}
        for entry in git('ls-tree', '-r', '-z', commit, 'b_lang', 'b_examples', 'go', 'rust', 'dotnet').split(b'\0'):
            if entry:
                header, name = entry.split(b'\t')
                files[name.decode()] = header.split()[2].decode()
        old = snapshots.get(parent, {})
        changes = {path: delta(old.get(path), sha)
                   for path, sha in files.items() if old.get(path) != sha}
        changes.update(dict.fromkeys(old.keys() - files.keys()))
        raw = json.dumps(changes, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
        packed = lzma.compress(raw, preset=6)
        (OUT / f'{edition}.xz').write_bytes(packed)
        catalog[edition] = {'commit': commit, 'parent': parent, 'sha256': hashlib.sha256(packed).hexdigest()}
        snapshots[edition] = files
        previous = edition
    (OUT / 'catalog.json').write_text(json.dumps(catalog, indent=2) + '\n')


if __name__ == '__main__':
    main()
