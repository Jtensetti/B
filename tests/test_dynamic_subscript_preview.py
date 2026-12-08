"""A bad dynamic key raises a Bee type error, not a VM assertion."""
from pathlib import Path
import shutil
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


@pytest.mark.parametrize(("fixture", "expected_type", "valid", "invalid"), [
    ("dynamic-list-index-039-preview.bee", "Int", {b"0": b"left\n", b"-1": b"right\n", b"8": b"missing\n"},
     [b'"0"', b"true", b"null", b"0.5"]),
    ("dynamic-dict-key-039-preview.bee", "Text", {b'"17"': b"paid\n", b'"closed"': b"unknown\n"},
     [b"17", b"false", b"null", b"[]"]),
])
def test_preview_checks_dynamic_collection_key(tmp_path, frontends, fixture, expected_type, valid, invalid):
    source = tmp_path / "check.bee"
    source.write_bytes((Path(__file__).parent / "native_fixtures" / "editions" / fixture).read_bytes())

    def verify(command):
        for data, answer in valid.items():
            run = subprocess.run(command, input=data, capture_output=True, timeout=30)
            assert (run.returncode, run.stdout, run.stderr) == (0, answer, b""), run
        for data in invalid:
            run = subprocess.run(command, input=data, capture_output=True, timeout=30)
            assert run.returncode and not run.stdout and (b"expected " + expected_type.lower().encode()) in run.stderr.lower(), run
            assert b"interface conversion" not in run.stderr

    for command in frontends:
        verify([*command, "run", source, "--edition", PREVIEW])
    if shutil.which("node"):
        verify([*frontends[0], "run", source, "--edition", PREVIEW, "--backend", "js"])

    # The reference compiler still documents its strict-mode warning.
    strict = invoke(frontends[0], source, "check", PREVIEW, "--strict")
    assert strict.returncode and "W_DYNAMIC_TYPE" in strict.stderr, strict

    archives = []
    for i, command in enumerate(frontends):
        archive = tmp_path / f"lookup-{i}.hive"
        sealed = invoke(command, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for archive in archives:
        verify([*frontends[1], "run", archive])
