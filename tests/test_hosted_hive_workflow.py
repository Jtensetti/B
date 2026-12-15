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


pytestmark = pytest.mark.skipif(sys.platform not in {"linux", "darwin"}, reason="needs selectable POSIX pipes")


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

    # An owner with the three approvals can publish the checked bytes after
    # the source tree, provider and build tools have all gone away.
    go_file.write_text(stable.replace('return "invoice:" + s',
                                      'return strings.Join([]string{"invoice:", s}, "")'), encoding="utf-8")
    good = tmp_path / "refactored.hive"
    assert main([*args, "-o", str(good)]) == 0
    assert good.read_bytes() != before
    engine = native.engine()
    shutil.rmtree(root)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "replay-cache")}
    replay = subprocess.run([engine, "run", output], input=b"  123  \n", env=env, cwd=tmp_path,
                            capture_output=True, timeout=30)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, b"invoice:123\n", b""), replay

    def pinned(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() + "=" + str(path)

    published = tmp_path / "release.hive"
    for candidate in (tmp_path / "unqualified-pipeline.hive", good):
        data = subprocess.run([engine, "check-hive-stdio", pinned(output), pinned(candidate), pinned(cases),
                               "--publish", published], cwd=tmp_path, env=env, capture_output=True, timeout=40)
        if candidate != good:
            assert data.returncode == 1 and b"candidate stdout differs" in data.stderr, data
            assert not data.stdout and not published.exists()
        else:
            assert data.returncode == 0 and not data.stderr, data
            receipt = json.loads(data.stdout)
            assert receipt["hive_sha256"] == hashlib.sha256(good.read_bytes()).hexdigest()
            assert published.read_bytes() == good.read_bytes()
            proof = tmp_path / "receipt.json"
            proof.write_bytes(data.stdout)
            for args in [(published,), ("--baseline", output)]:
                replay = subprocess.run([engine, "run", "--publication", pinned(proof), *args], cwd=tmp_path,
                                        env=env, capture_output=True, input=b"  123  \n", timeout=30)
                assert (replay.returncode, replay.stdout, replay.stderr) == (0, b"invoice:123\n", b""), replay
    assert output.read_bytes() == before and cases.read_bytes() == before_cases


def test_workflow_full_pipes_and_early_close(tmp_path):
    size = bpack_workflow.WORKFLOW_LIMIT
    script = ("import sys; out=sys.stdout.buffer; err=sys.stderr.buffer; "
              f"out.write(b'x'*{size}); out.flush(); err.write(b'y'*{size}); err.flush(); "
              f"assert sys.stdin.buffer.read() == b'z'*{size}")
    run = bpack_workflow._run_bounded
    assert run([sys.executable, "-c", script], b"z" * size, tmp_path, {}) == (0, b"x" * size, b"y" * size)
    assert run([sys.executable, "-c", "print('done')"], b"z" * size, tmp_path, {}) == (0, b"done\n", b"")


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


def test_pinned_workflow_replays_expected_failures_before_publication(tmp_path, capsys):
    source, cases = tmp_path / "bill.bee", tmp_path / "cases.json"
    baseline, receipt, candidate = [tmp_path / name for name in ("old.hive", "old.json", "new.hive")]
    program = ("fn charge(n: Int) -> Int pure requires n >= 0 = n * 2\n"
               "let n: Int = read_json(next_line())\nprint charge(n)\n")
    source.write_text(program)
    rows = [{"stdin": "21", "stdout": "42\n"},
            {"stdin": "-1", "stdout": "", "stderr": "E_CONTRACT: Precondition of charge failed\n"}]
    cases.write_text(json.dumps(rows))
    options = ["build", str(source), "--target", "hive", "--edition", "0.39-preview",
               "--workflow-cases", str(cases), "--print-workflow-receipt"]
    assert main([*options, "-o", str(baseline)]) == 0
    receipt.write_text(capsys.readouterr().out)
    before = baseline.read_bytes()
    approved = json.loads(receipt.read_text())
    assert approved["hive_sha256"] == hashlib.sha256(before).hexdigest()
    update = [*options, "--workflow-baseline", str(baseline), str(receipt)]
    def blocked(why, output=candidate):
        assert main([*update, "-o", str(output)]) == 1
        logs = capsys.readouterr()
        assert why in logs.err and not logs.out, logs
        assert not candidate.exists() and baseline.read_bytes() == before
        assert not list(tmp_path.glob(".bee-workflow-*"))

    blocked("overlaps", baseline)
    receipt.write_text(json.dumps({**approved, "hive_sha256": "0" * 64}))
    blocked("baseline SHA-256")
    receipt.write_text(json.dumps(approved))
    cases.write_text(json.dumps(rows[:1]))
    blocked("cases receipt")
    cases.write_text(json.dumps(rows, indent=2))
    source.write_text(program.replace("charge", "debit"))
    blocked("stderr did not match")
    source.write_text(program.replace(" requires n >= 0", ""))
    blocked("exit status")
    source.write_text(program.replace("n * 2", "n + n"))
    assert main([*update, "-o", str(candidate)]) == 0
    released = json.loads(capsys.readouterr().out)
    assert released["cases_sha256"] == approved["cases_sha256"]
    assert released["hive_sha256"] == hashlib.sha256(candidate.read_bytes()).hexdigest()
    assert released["hive_sha256"] != approved["hive_sha256"]
    assert baseline.read_bytes() == before
    assert main([*update, "-o", str(candidate)]) == 1
    assert "exists" in capsys.readouterr().err and not list(tmp_path.glob(".bee-workflow-*"))


@pytest.mark.parametrize("error", ["", None, "E_BPACK: cannot launch\n", "E_CONTRACT: missing newline",
                                   "E_ASSERT: x\nextra\n", "E_VALUE: \n"])
def test_workflow_rejects_non_program_diagnostics(tmp_path, error):
    from b_lang.types import BError
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"stdin": "", "stdout": "", "stderr": error}]))
    with pytest.raises(BError, match="E_WORKFLOW_CASES"):
        bpack_workflow.load_workflow(cases, allow_errors=True)
