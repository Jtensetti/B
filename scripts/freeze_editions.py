"""Reproduce the offline source readers from immutable B repository commits."""
import argparse
import base64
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
0.1 59491fd2082f81475ac86ea4e96762b073950ecd
0.2 9ede9fba88c778b46ce31eb1ec9322a9124ff88d
0.3 ab742370e52bb7411f80573dfc0b25c06f5ac018
0.4 ab6ba8a025d78779d01f5c29827af9a5a90ec210
0.5 8d3b5ec94a1ca5ef0398e1279e61fbd0661e89b0
0.6 99c9ab838176fb5a85fe73d9f9a012165f245349
0.7 6b4b9a0069e824574f86d8bd51080a85cf58451e
0.8 6a10c61df623f79f2f0ead10731c962926c4d399
0.9 25c87459595bc2f7edc07246f50492eca2647401
0.10 162d9950ce2a22a87fc15bc66d86e5ef22e0d0f9
0.11 e44b1aee18b1458d290489daaafc9b5952cb4d50
0.12 5082a9fd47abc9340dde0979ea712ff3ddb3401b
0.13 b25af0a9bdfa91ca6e8f7d2dae53dbd12ab86758
0.14 7af39b07b555c02b9267755c94dad545d0bd510e
0.15 ab17aa807b135638caff451a336432a93c8f8dfd
0.16 716702ca0900919a614cd3877c434a5fb7f063d3
0.17 e1d0abc964f3d5ca498e87356e4e34d9edcee887
0.18 7ab4c6b77294a3ac1045ea7b2f2ab272f6945403
0.19 6a42f499c5a94ec667747c10a02fa078a2663c4b
0.20 3e36676e82104905c32a5502af4250515cafc278
0.21 478f403bf83d62ed33f9f74dd3b286666a5cd22e
0.22 6cac12d81e7c5f5d40ed9d1a2f1011ebcf4105bd
0.23 e0fceed98667b607672d5480467954bcfecdaa3a
0.24 11e19b5f8e01454eaac618e65ace78f95c6a3489
0.25 9f41246409237144a2633de56e8c5461e5b31f6e
0.26 b2ebdedc85907df9896878cb96e319f46c84ab2b
0.27 c92e72950d87fce75b6811e45c51ebe32a6c10cc
0.28 3051c6d8313c214894ff4130a5530327f1f1329c
0.29 2fe9a5c21772fb437883012f5f60469b8c0ae0dc
0.30 32fed72edea1d16d1e3f3e87f74a0caae17f8716
0.31 9e9f1c72d29d146804bf30585a993bfafe55c8fe
0.32 bc34569c1534aa31ab5efe2c616da219a9b1bf17
0.33-claude 872ccc448b405c44f24ffe94c9bca85a11b5fa0b
0.20.1 8a7740e1a806a2e3247830a26b4c68afc8265410 0.18
0.33 ec87a76090b9e010025112095519f406f236c2af 0.33-claude
0.37 9ae524f26f168d80b62cfbd7f30f7f40062d291e 0.33
0.38 e6a4f78f98b0bf979335cacdccde1ad2efa33fe2 0.37
0.39-preview db80db46b81ebe9c2e710d156576df54c6658741 0.38
'''


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def source_blobs(commit):
    files = {}
    raw = git('ls-tree', '-r', '-z', commit, 'b_lang', 'b_examples', 'go', 'rust', 'dotnet')
    for entry in raw.split(b'\0'):
        if not entry:
            continue
        header, name = entry.split(b'\t', 1)
        files[name.decode()] = header.split()[2].decode()
    catalog_blob = files.get('b_lang/editions/catalog.json')
    if catalog_blob:
        # Keep the original catalog. Omit only the nested payloads it actually
        # names and verify that each omitted blob matches the pinned checksum.
        for edition, entry in json.loads(blob(catalog_blob)).items():
            name = f'b_lang/editions/{edition}.xz'
            payload = git('cat-file', 'blob', files.pop(name))
            if hashlib.sha256(payload).hexdigest() != entry['sha256']:
                raise ValueError(f'{commit}: incorrect nested reader checksum for {name}')
    return files


@lru_cache(maxsize=None)
def blob(sha):
    return git('cat-file', 'blob', sha)


def delta(old, new):
    try:
        text = new.decode('utf-8')
    except UnicodeDecodeError:
        return {'base64': base64.b64encode(new).decode('ascii')}
    if old is None:
        return text
    try:
        before = old.decode('utf-8').splitlines(keepends=True)
    except UnicodeDecodeError:
        return text
    after = text.splitlines(keepends=True)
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
        files = source_blobs(commit)
        old = snapshots.get(parent, {})
        changes = {path: delta(blob(old[path]) if path in old else None, blob(sha))
                   for path, sha in files.items() if old.get(path) != sha}
        changes.update(dict.fromkeys(old.keys() - files.keys()))
        raw = json.dumps(changes, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
        packed = lzma.compress(raw, preset=6)
        (OUT / f'{edition}.xz').write_bytes(packed)
        catalog[edition] = {'commit': commit, 'parent': parent, 'sha256': hashlib.sha256(packed).hexdigest()}
        snapshots[edition] = files
        previous = edition
    (OUT / 'catalog.json').write_text(json.dumps(catalog, indent=2) + '\n')


def verify():
    from b_lang.editions import catalog, reader
    verified = 0
    for name, entry in catalog().items():
        with reader(name) as root:
            expected = source_blobs(entry['commit'])
            actual = {}
            for path in root.rglob('*'):
                if path.is_file():
                    data = path.read_bytes()
                    digest = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
                    actual[path.relative_to(root).as_posix()] = digest
            if actual != expected:
                raise SystemExit(f'Frozen compiler differs from {entry["commit"]} for edition {name}')
            verified += len(actual)
    print(f'Verified {len(catalog())} source editions, {verified} historical file revisions')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verify every reconstructed file against its Git blob')
    if parser.parse_args().check:
        verify()
    else:
        main()
