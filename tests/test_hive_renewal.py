"""Approve a successor from pinned evidence after deleting both historical Hives."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from b_lang import native


EDITION = "0.39-preview"
CASES = [{"stdin": "41\n", "stdout": "82\n"},
         {"stdin": "-1\n", "stdout": "", "stderr": "E_CONTRACT: Precondition of rate failed\n"}]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pin(path):
    return digest(path) + "=" + str(path)


def call(vm, cwd, *args, error=None, data=b""):
    result = subprocess.run([vm, *args], cwd=cwd, input=data, capture_output=True, timeout=40,
                            env={**os.environ, "BPACK_CACHE": str(cwd / "run-cache")})
    if error is not None:
        assert result.returncode == 1 and not result.stdout and error in result.stderr, result
    else:
        assert result.returncode == 0 and not result.stderr, result
    return result.stdout


def build(vm, cwd, name, expr, *flags, contract=True):
    source = cwd / "rate.bee"
    check = " requires n >= 0" if contract else ""
    source.write_text(f"fn rate(n: Int) -> Int pure{check} = {expr}\n"
                      "let n: Int = read_json(next_line())\nprint rate(n)\n", encoding="utf-8")
    delivery = cwd / (name + ".hive")
    call(vm, cwd, "build", source, "--edition", EDITION, "--target", "hive", *flags, "-o", delivery)
    source.unlink()
    return delivery


def seed(vm, cwd, before, current, examples=CASES):
    cases = cwd / "cases.json"
    cases.write_text(json.dumps(examples), encoding="utf-8")
    release = cwd / ("approved" + current.suffix)
    receipt = cwd / "approval.json"
    receipt.write_bytes(call(vm, cwd, "check-hive-stdio", pin(before), pin(current), pin(cases),
                             "--publish", release, "--for-renewal"))
    assert digest(release) == digest(current)
    approval = json.loads(receipt.read_bytes())
    assert approval["format"] == "bee-hive-publication-v2"
    assert set(approval["renewal"]) == {"launch_sha256"}
    assert len(approval["renewal"]["launch_sha256"]) == 64
    return receipt, cases, release


@pytest.fixture
def releases(tmp_path):
    vm = Path(native.engine()).resolve()
    old = build(vm, tmp_path, "original", "n * 2")
    current = build(vm, tmp_path, "current", "n + n")
    candidate = build(vm, tmp_path, "candidate", "2 * n")
    assert len(set(map(digest, (old, current, candidate)))) == 3
    proof, cases, approved = seed(vm, tmp_path, old, current)
    return vm, old, current, candidate, proof, cases, approved


def test_renew_after_withdrawal_and_refuse_all_earlier_releases(tmp_path, releases):
    vm, old, current, candidate, proof, cases, approved = releases
    parent = json.loads(proof.read_bytes())
    call(vm, tmp_path, "verify", "--publication", pin(proof), "--baseline", old)
    assert call(vm, tmp_path, "run", "--publication", pin(proof), approved, data=b"9\n") == b"18\n"
    retired = {path: path.read_bytes() for path in (old, current)}
    for path in old, current, approved:
        path.unlink()

    blocked = build(vm, tmp_path, "blocked", "n + n + 1 - 1")
    member = json.loads(call(vm, tmp_path, "inspect", blocked))["targets"][0]["files"][0]["sha256"]
    first = tmp_path / "first.hive"
    receipt = tmp_path / "first.json"
    receipt.write_bytes(call(vm, tmp_path, "renew-hive", pin(proof), pin(candidate), cases,
                             "--deny-sha256", member.upper(), "--deny-sha256", member, "--publish", first))
    renewed = json.loads(receipt.read_bytes())
    assert renewed == {
        **parent, "baseline_sha256": parent["hive_sha256"], "hive_sha256": digest(candidate),
        "renewal": {**parent["renewal"], "previous_receipt_sha256": digest(proof),
                    "previous_engine_sha256": digest(vm),
                    "deny_sha256": sorted([member, parent["baseline_sha256"], parent["hive_sha256"]])},
    }
    assert digest(first) == digest(candidate)
    proof.unlink()
    candidate.unlink()
    call(vm, tmp_path, "verify", "--publication", pin(receipt), first)
    assert call(vm, tmp_path, "run", "--publication", pin(receipt), first, data=b"4\n") == b"8\n"
    second = tmp_path / "second.hive"
    update = tmp_path / "second.json"
    next_hive = build(vm, tmp_path, "replacement", "n + n + 0")
    update.write_bytes(call(vm, tmp_path, "renew-hive", pin(receipt), pin(next_hive), cases, "--publish", second))
    last = json.loads(update.read_bytes())
    assert last["renewal"]["previous_receipt_sha256"] == digest(receipt)
    assert last["renewal"]["deny_sha256"] == sorted(renewed["renewal"]["deny_sha256"] + [digest(first)])
    assert last["baseline_sha256"] == digest(first) and last["hive_sha256"] == digest(second)
    call(vm, tmp_path, "verify", "--publication", pin(update), second)
    assert call(vm, tmp_path, "run", "--publication", pin(update), second, data=b"8\n") == b"16\n"

    for path, data in retired.items():
        path.write_bytes(data)
    for command in ("run", "verify"):
        call(vm, tmp_path, command, "--publication", pin(update), "--baseline", first, error=b"superseded")
    output = tmp_path / "forbidden.hive"
    for path in old, current, first:
        call(vm, tmp_path, "renew-hive", pin(update), pin(path), cases, "--publish", output, error=b"denied candidate")
    call(vm, tmp_path, "renew-hive", pin(update), pin(blocked), cases, "--publish", output, error=b"denied Hive member")
    call(vm, tmp_path, "renew-hive", pin(update), pin(second), cases, "--publish", output, error=b"different Hive")
    assert not output.exists()


def test_renewal_requires_exact_pins_and_matching_observations(tmp_path, releases):
    vm, old, current, candidate, proof, cases, approved = releases
    output = tmp_path / "new.hive"
    bad = build(vm, tmp_path, "incorrect", "n * 3")
    silent = build(vm, tmp_path, "silent", "n * 2", contract=False)
    extra = build(vm, tmp_path, "new-requirement", "n * 2", "--requires", "remote ledger")
    changed = tmp_path / "changed.json"
    changed.write_bytes(cases.read_bytes() + b"\n")
    legacy = tmp_path / "legacy.json"
    legacy.write_bytes(call(vm, tmp_path, "check-hive-stdio", pin(old), pin(current), pin(cases),
                            "--publish", "legacy.hive"))
    assert json.loads(legacy.read_bytes())["format"] == "bee-hive-publication-v1"
    stale = "0" * 64 + "="
    before = {p: digest(p) for p in (proof, cases, approved, old, current, candidate)}
    for record, archive, examples, flags, reason in [
        (pin(legacy), pin(candidate), cases, [], b"lacks a launch contract"),
        (stale + str(proof), pin(candidate), cases, [], b"receipt SHA-256 mismatch"),
        (pin(proof), stale + str(candidate), cases, [], b"candidate: Hive SHA-256 mismatch"),
        (pin(proof), pin(candidate), changed, [], b"cases SHA-256 mismatch"),
        (pin(proof), pin(bad), cases, [], b"case 1: candidate stdout differs"),
        (pin(proof), pin(silent), cases, [], b"case 2: candidate"),
        (pin(proof), pin(extra), cases, [], b"launch contract mismatch"),
        (pin(proof), pin(old), cases, [], b"denied candidate"),
        (pin(proof), pin(candidate), cases, ["--deny-sha256", digest(vm)], b"denied publication engine"),
        (pin(proof), pin(candidate), cases, ["--deny-sha256", digest(candidate)], b"denied candidate"),
        (pin(proof), pin(candidate), cases, ["--deny-sha256", "bad"], b"bvm renew-hive"),
    ]:
        call(vm, tmp_path, "renew-hive", record, archive, examples, *flags, "--publish", output, error=reason)
        assert not output.exists()
    for path in (approved, old, candidate, proof):
        call(vm, tmp_path, "renew-hive", pin(proof), pin(candidate), cases, "--publish", path,
             error=b"new output path")
    assert {p: digest(p) for p in before} == before

    def publish(_):
        return subprocess.run([vm, "renew-hive", pin(proof), pin(candidate), cases, "--publish", output],
                              cwd=tmp_path, capture_output=True, timeout=40)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(publish, range(2)))
    assert sorted(result.returncode for result in results) == [0, 1], results
    assert not next(r.stdout for r in results if r.returncode)
    assert digest(output) == digest(candidate)
    assert not list(tmp_path.glob(".bee-pinned-*"))


def test_canonical_receipts_and_contract_checks_survive_repinning(tmp_path, releases):
    vm, old, current, candidate, proof, cases, approved = releases
    forged = tmp_path / "forged.json"
    output = tmp_path / "new.hive"
    seed_bytes = proof.read_bytes()
    launch = json.loads(seed_bytes)["renewal"]["launch_sha256"].encode()
    for source, replacement, reason in [
        (b'"case_count":2', b'"case_count":2,"case_count":2', b"noncanonical"),
        (b'"case_count":2', b'"case_count":1', b"case count mismatch"),
        (b'"case_count":2', b'"case_count":0', b"invalid publication receipt"),
        (b'"standalone":false', b'"standalone":true', b"matching delivery kinds"),
        (b'"renewal":', b'"approved":false,"renewal":', b"noncanonical"),
        (launch, b"0" * 64, b"launch contract mismatch"),
        (b'publication-v2', b'publication-v1', b"invalid publication receipt"),
    ]:
        forged.write_bytes(seed_bytes.replace(source, replacement))
        call(vm, tmp_path, "renew-hive", pin(forged), pin(candidate), cases, "--publish", output, error=reason)
        assert not output.exists()
    payload = json.loads(call(vm, tmp_path, "inspect", candidate))["targets"][0]["files"][0]["sha256"]
    accepted = call(vm, tmp_path, "renew-hive", pin(proof), pin(candidate), cases, "--publish", output)
    for change in ("drop-policy", "duplicate", "deny-member", "launch"):
        record = json.loads(accepted)
        evidence = record["renewal"]
        if change == "drop-policy":
            del evidence["deny_sha256"]
        elif change == "duplicate":
            evidence["deny_sha256"].append(evidence["deny_sha256"][-1])
        elif change == "deny-member":
            evidence["deny_sha256"] = sorted(evidence["deny_sha256"] + [payload])
        else:
            evidence["launch_sha256"] = "0" * 64
        forged.write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
        for command in ("verify", "run"):
            call(vm, tmp_path, command, "--publication", pin(forged), output,
                 error=b"denied Hive member" if change == "deny-member" else b"publication")


@pytest.mark.skipif(not shutil.which("go"), reason="requires a second native engine build")
def test_engine_change_without_program_change_or_old_engine(tmp_path, releases):
    vm, old, current, candidate, proof, cases, approved = releases
    other = tmp_path / "former-bvm.exe"
    src = Path(native.__file__).resolve().parent / "nativevm"
    subprocess.run(["go", "build", "-buildvcs=false", "-trimpath", "-ldflags=-buildid=renewal-test",
                    "-o", other, "."], env={**os.environ, "CGO_ENABLED": "0", "GOTOOLCHAIN": "local"},
                   cwd=src, check=True, timeout=180)
    assert digest(other) != digest(vm)
    approved.unlink()
    proof, cases, approved = seed(other, tmp_path, old, current)
    previous = digest(other)
    binary = other.read_bytes()

    # An executable snapshot embeds a second launcher under an ordinary
    # archive entry. Replacing the enclosing archive must not hide an old one.
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()

    def snapshot(builder, program, name):
        exe = snapshots / "packed.exe"
        hive = snapshots / (name + ".hive")
        call(builder, snapshots, "pack", "--expect-sha256", digest(program), program, exe)
        call(builder, snapshots, "recover", exe, "-o", hive, "--executable-snapshot",
             "--expect-sha256", digest(exe), "--new")
        exe.unlink()
        return hive

    historical = snapshot(other, current, "historical")
    stale_launcher = snapshot(other, candidate, "stale")
    updated_launcher = snapshot(vm, candidate, "updated")
    earlier, examples, published = seed(other, snapshots, historical, historical)
    for path in old, current, other, historical, published:
        path.unlink()
    replacement = snapshots / "replacement.hive"
    call(vm, snapshots, "renew-hive", pin(earlier), pin(stale_launcher), examples,
         "--publish", replacement, error=b"embedded Hive launcher differs")
    assert not replacement.exists()
    call(vm, snapshots, "renew-hive", pin(earlier), pin(updated_launcher), examples, "--publish", replacement)
    assert digest(replacement) == digest(updated_launcher)

    call(vm, tmp_path, "verify", "--publication", pin(proof), approved, error=b"publication engine")
    renewed = tmp_path / "new.hive"
    receipt = tmp_path / "new.json"
    receipt.write_bytes(call(vm, tmp_path, "renew-hive", pin(proof), pin(approved), cases, "--publish", renewed))
    record = json.loads(receipt.read_bytes())
    assert record["engine_sha256"] == digest(vm) and record["renewal"]["previous_engine_sha256"] == previous
    assert previous in record["renewal"]["deny_sha256"]
    assert digest(approved) == digest(renewed)
    assert call(vm, tmp_path, "run", "--publication", pin(receipt), renewed, data=b"7\n") == b"14\n"
    other.write_bytes(binary)
    other.chmod(0o700)
    call(other, tmp_path, "renew-hive", pin(receipt), pin(candidate), cases, "--publish", "rollback.hive",
         error=b"denied publication engine")
    assert not (tmp_path / "rollback.hive").exists()


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="uses a POSIX hosted entry")
def test_hosted_replay_starts_only_the_approved_successor(tmp_path):
    vm = Path(native.engine()).resolve()
    log = tmp_path / "events"
    arch = {"aarch64": "arm64", "x86_64": "amd64"}.get(platform.machine(), platform.machine())

    def archive(name, *, entry="job", extra=(), targets=1, payload=b"daily"):
        command = f'#!/bin/sh\necho {name} >> "$1"\necho ok\n'.encode()
        files = []
        output = tmp_path / (name + ".hive")
        with ZipFile(output, "w") as archive:
            for path, data in ((entry, command), ("rates", payload)):
                sha = hashlib.sha256(data).hexdigest()
                files.append({"path": path, "size": len(data), "executable": path == entry, "sha256": sha})
                archive.writestr("blobs/" + sha, data)
            target = {"os": sys.platform, "arch": arch, "entry": entry, "args": [str(log), *extra], "files": files}
            archive.writestr("bpack.json", json.dumps({
                "format": "bpack", "version": 1, "edition": EDITION, "targets": [target] * targets,
                "external_requirements": ["POSIX shell"],
            }))
        return output

    old, current, fix = archive("original"), archive("current"), archive("patched")
    receipt, cases, release = seed(vm, tmp_path, old, current, [{"stdin": "", "stdout": "ok\n"}])
    assert log.read_text().splitlines() == ["original", "current"]
    assert str(log) not in receipt.read_text()
    log.unlink()
    for path in old, current, release:
        path.unlink()
    with ZipFile(fix) as zip_file:
        files = json.loads(zip_file.read("bpack.json"))["targets"][0]["files"]
    output = tmp_path / "renewed.hive"
    for path, flags, reason in [
        (archive("argument", extra=("extra",)), [], b"launch contract mismatch"),
        (archive("renamed", entry="other"), [], b"launch contract mismatch"),
        (archive("many", targets=2), [], b"single target"),
        (fix, ["--deny-sha256", digest(vm)], b"denied publication engine"),
        (fix, ["--deny-sha256", digest(fix)], b"denied candidate"),
        (fix, ["--deny-sha256", files[0]["sha256"]], b"denied Hive member"),
        (fix, ["--deny-sha256", files[1]["sha256"]], b"denied Hive member"),
    ]:
        call(vm, tmp_path, "renew-hive", pin(receipt), pin(path), cases, *flags, "--publish", output, error=reason)
        assert not log.exists() and not output.exists()
    renewed = tmp_path / "successor.json"
    renewed.write_bytes(call(vm, tmp_path, "renew-hive", pin(receipt), pin(fix), cases, "--publish", output))
    call(vm, tmp_path, "verify", "--publication", pin(renewed), output)
    call(vm, tmp_path, "run", "--publication", pin(renewed), output, "--extra", error=b"extra program arguments")
    assert log.read_text().splitlines() == ["patched"]
    assert call(vm, tmp_path, "run", "--publication", pin(renewed), output) == b"ok\n"
    assert log.read_text().splitlines() == ["patched", "patched"]


@pytest.mark.skipif(sys.platform != "linux" or platform.machine() not in ("x86_64", "aarch64"),
                    reason="self-contained C ABI Hives require Linux x86-64 or ARM64")
def test_standalone_renewal_replaces_a_native_provider_and_checks_its_launcher(tmp_path, monkeypatch):
    if not shutil.which("cc") or not shutil.which("go"):
        pytest.skip("native fixture requires a C compiler and Go")
    monkeypatch.delenv("BVM", raising=False)
    vm = Path(native.engine(cabi=True)).resolve()
    project = tmp_path / "provider"
    project.mkdir()
    (project / "LICENSE").write_text("Local test fixture", encoding="utf-8")
    (project / "rate.json").write_text(json.dumps({
        "library": "libtest.so", "license": "LICENSE",
        "functions": [{"name": "double", "symbol": "twice", "type": "i64", "arity": 1}],
    }), encoding="utf-8")
    (project / "invoice.bee").write_text("print rate.double(41)\n", encoding="utf-8")

    def build_native(name, expression):
        target = tmp_path / name
        (project / "rate.c").write_text("#include <stdint.h>\n"
                                        f"int64_t twice(int64_t x) {{ return {expression}; }}\n", encoding="utf-8")
        subprocess.run(["cc", "-shared", "-fPIC", "-o", "libtest.so", "rate.c"], cwd=project, check=True, timeout=30)
        lib_digest = digest(project / "libtest.so")
        call(vm, project, "build-native-hive", "invoice.bee", "--edition", EDITION, "--provider", "rate=rate.json",
             "--self-contained", "-o", target)
        return target, lib_digest

    old, withdrawn = build_native("former", "x + x")
    # Keep a real behavioral change outside the approved domain. Optimizers
    # can reduce x * 2 and x + x to the very same shared object at -O0.
    fixed, replacement = build_native("patched", "x > INT64_MAX / 2 ? INT64_MAX : (x < INT64_MIN / 2 ? INT64_MIN : x + x)")
    wrong, _ = build_native("drift", "x * 3")
    assert withdrawn != replacement
    proof, cases, release = seed(vm, tmp_path, old, old, [{"stdin": "", "stdout": "82\n"}])
    shutil.rmtree(project)
    old.unlink()
    release.unlink()
    changed = tmp_path / "altered-launcher"
    data = bytearray(fixed.read_bytes())
    data[8] ^= 1  # ELF ABI version byte, outside the embedded archive.
    changed.write_bytes(data)
    output = tmp_path / "next"
    for path, flags, reason in [
        (wrong, [], b"case 1: candidate stdout differs"),
        (fixed, ["--deny-sha256", replacement], b"denied Hive member"),
        (changed, [], b"embedded Hive launcher differs"),
    ]:
        call(vm, tmp_path, "renew-hive", pin(proof), pin(path), cases, *flags, "--publish", output, error=reason)
        assert not output.exists()
    renewal = tmp_path / "next.json"
    renewal.write_bytes(call(vm, tmp_path, "renew-hive", pin(proof), pin(fixed), cases,
                             "--deny-sha256", withdrawn, "--publish", output))
    assert os.access(output, os.X_OK)
    call(vm, tmp_path, "verify", "--publication", pin(renewal), output)
    assert call(output, tmp_path) == b"82\n"


def test_zip_renewal_carries_revocations_beyond_the_old_receipt_limit(tmp_path):
    vm = Path(native.engine()).resolve()
    requirements = ("--requires", "offline rates")
    current = build(vm, tmp_path, "original", "n + n", *requirements)
    other = build(vm, tmp_path, "patched", "n * 2", *requirements)
    candidate = build(vm, tmp_path, "third", "2 * n", *requirements)
    proof, cases, approved = seed(vm, tmp_path, current, current)
    current.unlink()
    approved.unlink()
    # Carry enough independently withdrawn identities to exceed the v1
    # receipt bound. Deny a payload which will appear in the next update.
    with ZipFile(candidate) as zipped:
        member = json.loads(zipped.read("bpack.json"))["targets"][0]["files"][0]["sha256"]
    retired = [hashlib.sha256(str(n).encode()).hexdigest() for n in range(64)] + [member]
    flags = [item for value in retired for item in ("--deny-sha256", value)]
    second = tmp_path / "second.hive"
    receipt = tmp_path / "second.json"
    receipt.write_bytes(call(vm, tmp_path, "renew-hive", pin(proof), pin(other), cases, *flags, "--publish", second))
    assert receipt.stat().st_size > 4096
    assert set(retired) <= set(json.loads(receipt.read_bytes())["renewal"]["deny_sha256"])
    assert call(vm, tmp_path, "run", "--publication", pin(receipt), second, data=b"7\n") == b"14\n"
    call(vm, tmp_path, "renew-hive", pin(receipt), pin(candidate), cases, "--publish", "blocked.hive",
         error=b"denied Hive member")
    assert not (tmp_path / "blocked.hive").exists()


def test_renewal_agrees_with_policy_and_previous_cases(tmp_path, releases):
    vm, _, _, candidate, proof, cases, _ = releases
    args = ("renew-hive", pin(proof), pin(candidate), cases, "--cases-sha256")
    target = tmp_path / "next.hive"
    for extra, message in [(("0" * 64,), b"policy cases SHA-256"),
                           ((digest(cases), "--cases-sha256", digest(cases)), b"duplicate cases SHA-256")]:
        call(vm, tmp_path, *args, *extra, "--publish", target, error=message)
        assert not target.exists()
    evidence = call(vm, tmp_path, *args, digest(cases).upper(), "--deny-sha256", "0" * 64,
                    "--publish", target)
    assert digest(target) == digest(candidate)
    assert json.loads(evidence)["cases_file_sha256"] == digest(cases)


def test_declarative_renewal_after_originals_are_removed(tmp_path, releases):
    vm, old, current, candidate, proof, cases, approved = releases
    compiler = Path(__file__).resolve().parents[1] / "bootstrap" / "hive-policy" / "compiler.bee"
    archive = tmp_path / "policy.hive"
    driver = Path(os.environ.get("POLICY_BEE", vm)).resolve(strict=True)
    call(driver, tmp_path, "build", compiler, "--edition", EDITION, "--target", "hive", "-o", archive)
    rejected = digest(old)
    for path in old, current, approved:
        path.unlink()
    lines = ["hive renewal 1", f"previous {digest(proof)} {proof.name}",
             f"candidate {digest(candidate)} {candidate.name}", f"cases {digest(cases)} {cases.name}",
             "withdraw " + rejected, "withdraw " + "f" * 64, "publish releases/new.hive"]

    def compile_policy(entries):
        source = ("\r\n".join(entries) + "\r\n").encode()
        return json.loads(call(driver, tmp_path, "run", archive, data=source))

    for idx, replacement, expected in [
        (0, "hive renewal 2", "E_VERSION"), (1, "other x", "E_DIRECTIVE"),
        (3, "cases", "E_ARITY"), (3, "", "E_MISSING"), (1, lines[2], "E_DUPLICATE"),
        (4, lines[5], "E_DUPLICATE"), (3, "cases xyz cases.json", "E_SHA256"),
        (6, "publish ../new.hive", "E_PATH"), (6, "publish con.hive", "E_PATH"),
        (6, "publish ./new.hive", "E_PATH"), (6, "publish /tmp/new.hive", "E_PATH"),
        (6, "publish new;cmd.hive", "E_PATH"), (6, "publish new", "E_DELIVERY"),
        (6, "publish candidate.hive", "E_PATH_CONFLICT"),
        (6, "publish cases.json/new.hive", "E_PATH_CONFLICT"),
        (4, "withdraw " + digest(candidate), "E_WITHDRAWN"),
    ]:
        changed = lines.copy()
        changed[idx] = replacement
        problem = compile_policy(changed)
        assert problem["error"] == expected and problem["line"] > 0 and "argv" not in problem
    assert compile_policy(lines + [""] * 130)["error"] == "E_LIMIT"
    plan = compile_policy(lines)
    assert plan == compile_policy(lines[:1] + list(reversed(lines[1:])))
    assert plan["format"] == "bee-hive-renewal-policy-v1"
    assert plan["argv"] == [
        "renew-hive", f"{digest(proof)}={proof.name}", f"{digest(candidate)}={candidate.name}", cases.name,
        "--deny-sha256", rejected, "--deny-sha256", "f" * 64,
        "--cases-sha256", digest(cases), "--publish", "releases/new.hive"]
    (tmp_path / "releases").mkdir()
    receipt = tmp_path / "new.json"
    receipt.write_bytes(call(vm, tmp_path, *plan["argv"]))
    product = tmp_path / plan["publish"]
    assert digest(product) == digest(candidate)
    assert call(vm, tmp_path, "run", "--publication", pin(receipt), product, data=b"8\n") == b"16\n"
