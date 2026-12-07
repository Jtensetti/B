"""Verify composed behavior before publishing an ordinary Preview Hive."""
import json
import shutil
import subprocess
import sys
import zipfile

import pytest

from b_lang import bpack_workflow, native, qualification
from b_lang.cli import main


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="ordinary workflow check uses Linux pipes")


def test_hosted_hive_checks_composed_go_before_replacement(tmp_path, monkeypatch):
    pytest.importorskip("PyInstaller")
    if not shutil.which("go"):
        pytest.skip("needs Go to seal")
    root = tmp_path / "source"
    provider = root / "policy"
    provider.mkdir(parents=True)
    (provider / "go.mod").write_text("module b.test/workflow\n\ngo 1.22\n", encoding="utf-8")
    go_file = provider / "policy.go"
    stable = (
        'package policy\nimport "strings"\n'
        'func Clean(s string) string { return strings.TrimSpace(s) }\n'
        'func Label(s string) string { return "invoice:" + s }\n')
    go_file.write_text(stable, encoding="utf-8")
    source = root / "quote.bee"
    source.write_text('use go:"./policy" as p\nprint p.Label(p.Clean(read_input()))\n', encoding="utf-8")
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"stdin": "  123  \n", "stdout": "invoice:123\n"}]), encoding="utf-8")
    edition = "0.39-preview"
    with monkeypatch.context() as context:
        context.setenv("B_PROGRAM_DIR", str(root))
        observations = qualification.for_edition(source, {
            "go:./policy.Clean": [[" x "]],
            "go:./policy.Label": [["x"]],
        }, edition)
    lock = qualification.sidecar(source)
    qualification.write_lock(lock, observations)
    output = tmp_path / "deployed.hive"
    args = ["build", str(source), "--target", "hive", "--strict", "--edition", edition]
    before_cases = cases.read_bytes()
    assert main([*args, "--workflow-cases", str(cases), "-o", str(output)]) == 0
    before = output.read_bytes()
    with zipfile.ZipFile(output) as arch:
        meta = json.loads(arch.read("bpack.json"))
        for t in meta["targets"]:
            assert not any(f["path"].endswith("cases.json") for f in t["files"])

    go_file.write_text(stable.replace('return "invoice:" + s',
                                      'if s == "123" { return "wrong:123" }; return "invoice:" + s'), encoding="utf-8")
    # Retain exactly the same per-call observations: the drift only shows for
    # a composed workflow input that was not in the operation-level lock.
    assert main([*args, "-o", str(tmp_path / "unqualified-pipeline.hive")]) == 0
    assert main([*args, "--workflow-cases", str(cases), "-o", str(output)]) == 1
    assert before == output.read_bytes() and cases.read_bytes() == before_cases
    assert not list(tmp_path.glob(".bee-workflow-*"))

    engine = native.engine()
    shutil.rmtree(root)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "replay-cache")}
    replay = subprocess.run([engine, "run", output], input=b"  123  \n", env=env, cwd=tmp_path,
                            capture_output=True, timeout=30)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, b"invoice:123\n", b""), replay


def test_workflow_bounded_runner_stops_output_and_timeout(tmp_path, monkeypatch):
    arg = [sys.executable, "-c"]
    with pytest.raises(ValueError, match="output limit"):
        bpack_workflow._run_bounded([*arg, "print('x' * 65536)"], b"", tmp_path, {})
    monkeypatch.setattr(bpack_workflow, "_WORKFLOW_SECONDS", 0.1)
    with pytest.raises((TimeoutError, subprocess.TimeoutExpired)):
        bpack_workflow._run_bounded([*arg, "import time; time.sleep(10)"], b"", tmp_path, {})


def test_workflow_does_not_approve_a_candidate_changed_during_check(tmp_path, monkeypatch):
    from b_lang.types import BError

    archive = tmp_path / "candidate.hive"
    archive.write_bytes(b"first staged bytes")

    def finished(command, data, cwd, env):
        archive.write_bytes(b"different staged bytes")
        return 0, b"expected\n", b""

    monkeypatch.setattr(bpack_workflow, "_run_bounded", finished)
    with pytest.raises(BError, match="sealing candidate changed"):
        bpack_workflow.verify_archive("unused", archive, [{"stdin": "", "stdout": "expected\n"}], tmp_path)
