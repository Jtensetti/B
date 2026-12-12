"""Exercise release evidence checks using only public pilot material."""
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest


@pytest.fixture
def public_release(tmp_path, monkeypatch):
    folder = Path(__file__).resolve().parents[1] / "experiments/blind-library-upgrades"
    monkeypatch.syspath_prepend(str(folder))
    import release_score as gate

    repo = tmp_path / "repo"
    series = repo / gate.preflight.STUDY / gate.SERIES
    series.mkdir(parents=True)
    for path in ("evaluate.py", "PROTOCOL.md"):
        shutil.copy(folder / path, series.parent / path)
    shutil.copy(folder / gate.SERIES / "PLAN.md", series)

    def git(*args):
        return gate.preflight.git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args)

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "test reference")
    release = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", release)
    pilot = folder / "pilot"
    shutil.copy(pilot / "registration.json", series)
    (series / "CUSTODY.md").write_text("disclosed public test")
    git("add", ".")
    git("commit", "-qm", "test input")
    git("tag", gate.MARKER.removeprefix("refs/tags/"))
    args = SimpleNamespace(observations=pilot / "observations.json", oracle=pilot / "oracle.json",
                           registration_sha256=gate.file_hash(series / "registration.json"),
                           custody_sha256=gate.file_hash(series / "CUSTODY.md"),
                           observations_sha256=gate.file_hash(pilot / "observations.json"),
                           release=release, out=tmp_path / "score.json")
    return gate, repo, args


@pytest.mark.parametrize("field,reason", [
    ("release", "fetched main"), ("registration_sha256", "Registration receipt"),
    ("custody_sha256", "Custody receipt"), (None, "Plan differs"),
])
def test_release_rejects_mismatches_and_public_pilot(public_release, field, reason):
    gate, repo, args = public_release
    if field:
        setattr(args, field, "0" * 64)
    with pytest.raises(ValueError, match=reason):
        gate.check_release(repo, args)
    assert not args.out.exists()


def test_release_uses_locked_scorer_and_preserves_a_failed_report(public_release, monkeypatch):
    gate, repo, args = public_release
    # Stub only enrollment. Use the actual scorer, public labels and observations.
    monkeypatch.setattr(gate.preflight, "check_payload", lambda *_: {"engine": "0" * 40})
    with pytest.raises(ValueError, match="different engine"):
        gate.check_release(repo, args)
    monkeypatch.setattr(gate.preflight, "check_payload", lambda *_: {"engine": args.release})
    original = args.observations_sha256
    args.observations_sha256 = "0" * 64
    with pytest.raises(ValueError, match="observations hash"):
        gate.check_release(repo, args)
    args.observations_sha256 = original
    original_oracle = args.oracle
    args.oracle = args.observations
    with pytest.raises(ValueError, match="Oracle hash"):
        gate.check_release(repo, args)
    args.oracle = original_oracle
    assert not gate.check_release(repo, args)
    assert json.loads(args.out.read_bytes())["meets_numeric_gate"] is False
    with pytest.raises(FileExistsError):
        gate.check_release(repo, args)


def test_release_requires_all_numeric_conditions(public_release):
    gate, _, _ = public_release
    full = dict(cohort="confirmatory", meets_numeric_gate=True, detected=300, faults=300,
                controls=300, controls_accepted=300, distinct_fault_groups=300,
                conditional_lower_95=gate.evaluate.bound(300, 300))
    assert gate.passed(full)
    for field in ("detected", "faults", "controls", "controls_accepted", "distinct_fault_groups"):
        assert not gate.passed({**full, field: 299})
    assert not gate.passed({**full, "cohort": "pilot"})
    assert not gate.passed({**full, "conditional_lower_95": .98999})
    assert not gate.passed({**full, "meets_numeric_gate": False})
