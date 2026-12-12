"""Exercise custody packaging with disclosed pilot bytes only."""
import json
from pathlib import Path, PureWindowsPath
import shutil

import pytest


@pytest.fixture
def study(tmp_path, monkeypatch):
    folder = Path(__file__).resolve().parents[1] / "experiments/blind-library-upgrades"
    monkeypatch.syspath_prepend(str(folder))
    import blind_preflight as check

    repo = tmp_path / "repo"
    series = "confirmatory-1"
    root = repo / check.STUDY / series
    root.mkdir(parents=True)
    for path in ("evaluate.py", "PROTOCOL.md"):
        shutil.copy(folder / path, root.parent / path)
    shutil.copy(folder / series / "PLAN.md", root)
    (repo / ".gitignore").write_text("node_modules/\n")
    def git(*args):
        return check.git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args)
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "method")
    shutil.copytree(folder / "pilot/cases", root / "cases")
    reg = check.evaluate.read(folder / "pilot/registration.json")
    reg.update(engine=git("rev-parse", "HEAD"), cohort="confirmatory",
               plan_sha256=check.file_hash(root / "PLAN.md"))
    return check, git, repo, root, reg


def test_preflight_sees_ignored_npm_bytes_missing_from_commit(study):
    check, git, repo, root, reg = study
    module = root / "cases/c062bd/baseline/node_modules/example"
    module.mkdir(parents=True)
    (module / "index.d.ts").write_text("// packaging marker\n")
    reg["cases"] = check.evaluate.inventory(root / "cases")
    (root / "registration.json").write_text(json.dumps(reg))
    git("add", ".")
    git("commit", "-qm", "ignored npm")
    with pytest.raises(ValueError, match="Committed corpus differs"):
        check.check_commit(repo, root.name)
    git("add", "-f", str(module))
    git("commit", "--amend", "-qm", "include npm")
    with pytest.raises(ValueError, match="600 unlabeled"):
        check.check_commit(repo, root.name)


@pytest.mark.parametrize("filename,reason", [
    ("oracle.json", "private"), ("witnesses.json", "private"),
    ("PLAN.md", "Plan differs"), ("../evaluate.py", "assessor differs"),
])
def test_preflight_rejects_disclosure_and_changed_method(study, filename, reason):
    check, git, repo, root, reg = study
    (root / "registration.json").write_text(json.dumps(reg))
    (root / filename).write_text("test-only\n")
    git("add", ".")
    git("commit", "-qm", "invalid handoff")
    with pytest.raises(ValueError, match=reason):
        check.check_commit(repo, root.name)


def test_preflight_returns_receipt_without_measuring(study, monkeypatch):
    check, git, repo, root, reg = study
    # Stub only the inventory boundary. Never generate, classify or run trial cases.
    reg["cases"] = {f"{i:06x}": "0" * 64 for i in range(600)}
    monkeypatch.setattr(check.evaluate, "inventory", lambda root: reg["cases"])
    (root / "CUSTODY.md").write_text("Test")
    (root / "registration.json").write_text(json.dumps(reg))
    git("add", ".")
    git("commit", "-qm", "receipt test")
    monkeypatch.setattr(check, "STUDY", PureWindowsPath(check.STUDY))
    result = check.check_commit(repo, root.name)
    assert result["commit"] == git("rev-parse", "HEAD")
    assert result["registration_sha256"] == check.file_hash(root / "registration.json")
    assert result["destination"] == "custody/blind-confirmatory-1"
    assert git("status", "--porcelain") == ""


def test_upstream_versions_match_registered_host_families(study, monkeypatch):
    check, git, repo, root, reg = study
    series = "upstream-1"
    shutil.copy(check.evaluate.HERE / series / "PLAN.md", root)
    reg.update(engine=check.UPSTREAM_ENGINE, plan_sha256=check.file_hash(root / "PLAN.md"),
               cases={f"{i:06x}": "0" * 64 for i in range(600)})
    monkeypatch.setattr(check.evaluate, "inventory", lambda root: reg["cases"])
    (root / "registration.json").write_text(json.dumps(reg))
    good = dict(python="3.12.14", node="24.24.0", go="1.24.5", rust="1.100.1", dotnet="8.0.405")
    versions = root / "versions.json"
    versions.write_text(json.dumps(good))
    for text in ("", "lark==1.3.1", "# --hash=sha256:" + "a" * 64):
        (root / "requirements.lock").write_text(text)
        with pytest.raises(ValueError, match="requirements.lock"):
            check.check_payload(root, series)
    (root / "requirements.lock").write_text("lark==1.3.1 --hash=sha256:" + "a" * 64)
    assert check.check_payload(root, series)["engine"] == check.UPSTREAM_ENGINE
    for host, version in (("python", "3.13.0"), ("node", "25.1.0"), ("go", "1.25.0"),
                          ("rust", "1.100.0-nightly"), ("dotnet", "10.0.101"), ("dotnet", "8.0.x")):
        versions.write_text(json.dumps({**good, host: version}))
        with pytest.raises(ValueError, match=host):
            check.check_payload(root, series)
