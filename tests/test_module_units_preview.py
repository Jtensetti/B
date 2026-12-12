"""Preview source modules check quantities before erasing them to SI numbers."""
import hashlib
from pathlib import Path
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


SCALE = Path(__file__).with_name("native_fixtures") / "preview_scaled_module.bee"


@pytest.mark.parametrize("edition", ["0.37", "0.38"])
def test_frozen_scaled_module_keeps_the_historical_disagreement(frontends, edition):
    # These readers already disagreed before Preview. Do not reinterpret
    # either archived source edition when changing the Preview checker.
    reference, standalone = frontends
    old = invoke(reference, SCALE, "check", edition)
    assert old.returncode and "E_UNIT: Unknown unit 'pair'" in old.stderr, old
    native = invoke(standalone, SCALE, "check", edition)
    assert native.returncode == 0, native


def test_preview_scaled_module_preserves_checked_dimensions(tmp_path, frontends):
    model, source = tmp_path / "scale.bee", tmp_path / "invoice.bee"
    model.write_bytes(SCALE.read_bytes())
    source.write_text('import "./scale.bee" as s\n'
                      'print s.mass(3) as g\nprint s.mass(3) as parcel\nprint s.fee(5 kg)\nprint s.fee(s.mass(3))\n')
    expected = "12000.0\n6.0\n4\n8\n"
    builds = []
    for i, cli in enumerate(frontends):
        run = invoke(cli, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
        archive = tmp_path / f"invoice-{i}.hive"
        built = invoke(cli, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert not built.returncode, built
        builds.append((archive, hashlib.sha256(archive.read_bytes()).hexdigest()))
    model.unlink()
    source.unlink()
    for archive, pin in builds:
        result = subprocess.run([*frontends[1], "run", "--expect-sha256", pin, archive], text=True,
                                capture_output=True, timeout=30, cwd=tmp_path)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


@pytest.mark.parametrize("expr", ["s.fee(5)", "s.fee(5 m)", "s.mass(1)", "s.mass(1) as m"])
def test_preview_checked_module_does_not_accept_erased_floats(tmp_path, frontends, expr):
    model, source = tmp_path / "scale.bee", tmp_path / "invoice.bee"
    model.write_text("fn mass(n: Int) -> Mass = n * 2 kg\nfn fee(x: Mass) -> Int = if x > 5 kg then 8 else 4\n")
    source.write_text(f'import "./scale.bee" as s\nprint {expr}\n')
    archive = tmp_path / "failed.hive"
    for cli in frontends:
        rejected = invoke(cli, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert rejected.returncode and ("E_TYPE" in rejected.stderr or "E_UNIT" in rejected.stderr), rejected
        assert not archive.exists()


def test_preview_derived_scales_reject_zero_and_conflicting_imports(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    (tmp_path / "a.bee").write_bytes(SCALE.read_bytes())
    for factor in (0, 3):
        first = 'import "./a.bee" as a\n' if factor else ""
        source.write_text(first + 'import "./b.bee" as b\nprint b.mass(1) as kg\n')
        (tmp_path / "b.bee").write_text(SCALE.read_text().replace("2 kg", f"{factor} kg"))
        for cli in frontends:
            rejected = invoke(cli, source, "check")
            assert rejected.returncode and "E_UNIT" in rejected.stderr, rejected
