"""Verify composed behavior before publishing an ordinary Preview Hive."""
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile

import pytest

from b_lang import bpack_workflow, native, qualification
from b_lang.cli import main


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="ordinary workflow check uses Linux pipes")


def test_hosted_hive_checks_composed_go_before_replacement(tmp_path, monkeypatch, capsys):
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
    receipt_args = ["--workflow-cases", str(cases), "--print-workflow-receipt", "-o", str(output)]
    assert main([*args, *receipt_args]) == 0
    printed = capsys.readouterr()
    before = output.read_bytes()
    canonical = rb'[{"stdin":"  123  \n","stdout":"invoice:123\n"}]'
    assert json.loads(printed.out) == {
        "format": "bee-hive-workflow-v1",
        "hive_sha256": hashlib.sha256(before).hexdigest(),
        "cases_sha256": hashlib.sha256(canonical).hexdigest(),
        "case_count": 1,
    }
    assert "invoice:" not in printed.out
    with zipfile.ZipFile(output) as arch:
        meta = json.loads(arch.read("bpack.json"))
        for t in meta["targets"]:
            assert not any(f["path"].endswith("cases.json") for f in t["files"])

    go_file.write_text(stable.replace('return "invoice:" + s',
                                      'if s == "123" { return "wrong:123" }; return "invoice:" + s'), encoding="utf-8")
    # Retain exactly the same per-call observations: the drift only shows for
    # a composed workflow input that was not in the operation-level lock.
    assert main([*args, "-o", str(tmp_path / "unqualified-pipeline.hive")]) == 0
    capsys.readouterr()
    assert main([*args, *receipt_args]) == 1
    assert not capsys.readouterr().out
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


def test_workflow_case_receipt_ignores_json_key_order_and_escaping(tmp_path, monkeypatch):
    archive = tmp_path / "release.hive"
    archive.write_bytes(b"exact release bytes")
    monkeypatch.setattr(bpack_workflow, "_run_bounded", lambda *args: (0, "svar 🐝".encode(), b""))
    rows = [{"stdin": "räk", "stdout": "svar 🐝"}]
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    b.write_text(' [ {"stdout":"svar 🐝", "stdin":"räk"} ] ', encoding="utf-8")
    probes = []
    for casefile in (a, b):
        work = tmp_path / casefile.stem
        work.mkdir()
        probes.append(bpack_workflow.verify_archive("unused", archive, bpack_workflow.load_workflow(casefile), work))
    assert probes[0] == probes[1]
    assert probes[0]["case_count"] == 1
    assert "svar" not in json.dumps(probes[0])


@pytest.mark.parametrize("options", [[], ["--node-only", "--workflow-cases", "cases.json"]])
def test_workflow_receipt_requires_regular_workflow_cases(tmp_path, options, capsys):
    source = tmp_path / "main.bee"
    source.write_text('print "ready"\n', encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["build", str(source), "--target", "hive", "--print-workflow-receipt", *options])
    assert exc.value.code == 2
    assert "--print-workflow-receipt requires" in capsys.readouterr().err
    assert not source.with_suffix(".hive").exists()
