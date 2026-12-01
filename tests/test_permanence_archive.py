"""Recalculate the archived verdicts without invoking the participants again."""
import hashlib
import json
from pathlib import Path
import zipfile
from runpy import run_path


STUDY = Path(__file__).resolve().parents[1] / 'experiments' / 'permanence'


def test_permanence_archive_matches_published_verdicts():
    collector = run_path(str(STUDY / 'collect.py'))
    platforms = collector['PLATFORMS']
    artifacts = STUDY / 'artifacts'
    manifest = json.loads((artifacts / 'manifest.json').read_text())
    published = json.loads((STUDY / 'results.json').read_text())
    assert (manifest['run_id'], manifest['head_sha'], published['run_attempt']) == (
        published['run_id'], published['head_sha'], 1)
    expected = {'historical-cases.zip', *(f'permanence-{p}.zip' for p in platforms)}
    assert {row['name'] for row in manifest['archives']} == expected
    for row in manifest['archives']:
        assert hashlib.sha256((artifacts / row['name']).read_bytes()).hexdigest() == row['sha256']
    with zipfile.ZipFile(artifacts / 'historical-cases.zip') as archive:
        corpus = json.loads(archive.read('historical-cases.json'))
    cases = sum(map(len, corpus.values()))
    reproduced = []
    for platform in platforms:
        with zipfile.ZipFile(artifacts / f'permanence-{platform}.zip') as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        verdict = collector['platform_verdict'](files, platform)
        assert verdict['replay']['cases'] == cases
        assert verdict['replay']['editions'] == len(corpus)
        assert verdict['replay']['executed'] >= 485
        swaps = json.loads(files['swaps.json'])['scenarios']
        assert len({row['id'] for row in swaps}) == len(swaps) == 10
        for row in swaps:
            assert row['sealed_offline_ok'] and row['breaking_v2_blocked_and_preserved']
            assert row['adapter_upgrade_ok'] and row['client_bytes_changed'] == 0
        reproduced.append(verdict)
    assert published['platforms'] == reproduced
    assert published['condition4'] == all(row['condition4'] for row in reproduced)
