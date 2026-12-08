"""Both writers preserve the same compact wire contract; malformed capsules never start."""
import hashlib
import json
import os
import struct
from pathlib import Path
import subprocess
import sys
import zlib

import pytest

from b_lang import bpack, native


@pytest.mark.parametrize("writer", ["b", "bvm"])
def test_compact_program_is_portable_and_independently_decodable(tmp_path, writer):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("print 6*7\n")
    output = src.with_suffix(".bpack")
    if writer == "b":
        bpack.build(src, output, edition="0.33")
    else:
        subprocess.run([vm, "build", src, "--target", "bpack", "--edition", "0.33", "-o", output], check=True)
    src.unlink()
    data = output.read_bytes()
    assert data[:2] == b"B2"
    assert data[2:6] == struct.pack("<I", zlib.crc32(data[6:]))
    assert (len(data) - 6) * 0.05 >= 6  # the header stays within the 5% format budget
    inflater = zlib.decompressobj(wbits=-15)
    raw = inflater.decompress(data[6:]) + inflater.flush()
    assert inflater.eof and not inflater.unused_data
    manifest = json.loads(subprocess.check_output([vm, "inspect", output]))
    assert manifest["edition"] == json.loads(raw)["language_edition"] == "0.33"
    f, = manifest["targets"][0]["files"]
    assert f["sha256"] == hashlib.sha256(raw).hexdigest() and f["size"] == len(raw)
    assert subprocess.check_output([vm, "verify", output]).startswith(b"Verified 1 ")
    assert subprocess.check_output([vm, "run", output], text=True) == "42\n"
    assert subprocess.check_output([vm, output], text=True) == "42\n"

    def repack(stream):
        return b"B2" + struct.pack("<I", zlib.crc32(stream)) + stream

    unmarked = json.loads(raw)
    del unmarked["language_edition"]
    mutated = bytearray(data)
    mutated[2] ^= 1
    for invalid in [mutated, data[:-1], data + b"x", repack(data[6:] + b"x"),
                    repack(zlib.compress(json.dumps(unmarked).encode(), wbits=-15))]:
        output.write_bytes(invalid)
        for action in ["run", "verify", "inspect"]:
            result = subprocess.run([vm, action, output], capture_output=True)
            assert result.returncode and not result.stdout


def test_legacy_bpb1_capsule_still_runs(tmp_path):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("print 6*7\n")
    bpack.build(src, src.with_suffix(".bpack"), edition="0.33")
    data = src.with_suffix(".bpack").read_bytes()
    legacy = tmp_path / "legacy.bpack"
    legacy.write_bytes(b"BPB1" + hashlib.sha256(data[6:]).digest() + data[6:])
    assert subprocess.check_output([vm, "run", legacy], text=True) == "42\n"
    damaged = bytearray(legacy.read_bytes())
    damaged[5] ^= 1
    legacy.write_bytes(damaged)
    assert subprocess.run([vm, "run", legacy], capture_output=True).returncode


def test_requirements_and_unmarked_bir_keep_the_zip_representation(tmp_path):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("print 42\n")
    package = src.with_suffix(".bpack")
    bpack.build(src, package, external_requirements=["archive keeper"])
    assert package.read_bytes().startswith(b"PK")
    assert json.loads(subprocess.check_output([vm, "inspect", package]))["external_requirements"] == ["archive keeper"]
    legacy = Path(__file__).parent / "native_fixtures/v1.bir"
    subprocess.run([vm, "build", legacy, "--target", "bpack", "--edition", "0.1", "-o", package], check=True)
    assert package.read_bytes().startswith(b"PK")
    manifest = json.loads(subprocess.check_output([vm, "inspect", package]))
    assert manifest["edition"] == "0.1"
    assert subprocess.check_output([vm, package], text=True) == "42\n"



def test_hive_records_native_requirements_and_gates_declared_externals(tmp_path):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("print 42\n")
    output = src.with_suffix(".hive")
    build = [vm, "build", src, "--target", "hive", "--edition", "0.38"]
    gate = [vm, "verify", "--no-declared-externals", output]
    subprocess.run(build, check=True)
    assert output.read_bytes().startswith(b"B2")
    subprocess.run(gate, check=True)
    subprocess.run([*build, "--requires", "rates service", "--requires=smart card",
                    "--requires", "rates service"], check=True)
    assert output.read_bytes().startswith(b"PK")
    manifest = json.loads(subprocess.check_output([vm, "inspect", output]))
    assert manifest["external_requirements"] == ["rates service", "smart card"]
    subprocess.run([vm, "verify", output], check=True)
    result = subprocess.run(gate, capture_output=True, text=True)
    assert result.returncode and not result.stdout
    assert "Hive declares external requirements" in result.stderr
    assert "rates service" in result.stderr and "smart card" in result.stderr
    partial_gate = subprocess.run([vm, "verify", "--allow-requirement", "rates service", output],
                                  capture_output=True, text=True)
    assert partial_gate.returncode and not partial_gate.stdout and "smart card" in partial_gate.stderr
    assert "rates service" not in partial_gate.stderr
    subprocess.run([vm, "verify", "--allow-requirement", "rates service", "--allow-requirement",
                    "smart card", output], check=True)
    invalid = subprocess.run([vm, "build", src, "--target", "comb", "--requires", "smart card"],
                             capture_output=True, text=True)
    assert invalid.returncode and "--requires is a Hive build option" in invalid.stderr
    src.unlink()
    assert subprocess.check_output([vm, "run", output], text=True) == "42\n"

def test_oversized_compact_extent_rejected_before_decompression(tmp_path):
    vm = native.engine()
    path = tmp_path / "too-big.bpack"
    with path.open("wb") as stream:
        stream.write(b"BPB1")
        stream.truncate((256 << 20) + 37)
    result = subprocess.run([vm, "verify", path], capture_output=True)
    assert result.returncode and b"oversized" in result.stderr


def test_pack_compact_hive_as_an_executable_without_source(tmp_path):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("let amount: Int = read_json(read_input())\nprint amount + 7\n")
    capsule = src.with_suffix(".hive")
    build = [vm, "build", src, "--target", "hive", "--edition", "0.38"]
    subprocess.run(build, check=True, timeout=30)
    raw_hive = capsule.read_bytes()
    assert raw_hive.startswith(b"B2")
    raw_comb = zlib.decompress(raw_hive[6:], wbits=-15)
    legacy = tmp_path / "legacy.bpack"
    legacy.write_bytes(b"BPB1" + hashlib.sha256(raw_hive[6:]).digest() + raw_hive[6:])
    required = tmp_path / "needs-service.hive"
    subprocess.run([*build, "--requires", "rates service", "-o", required], check=True, timeout=30)
    damaged = tmp_path / "damaged.hive"
    changed = bytearray(raw_hive)
    changed[2] ^= 1
    damaged.write_bytes(changed)
    src.unlink()

    recipient = tmp_path / "recipient"
    recipient.mkdir()
    env = {"PATH": "", "HOME": str(recipient)}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    for i, archive in enumerate((capsule, legacy)):
        binary = recipient / (f"answer{i}.exe" if os.name == "nt" else f"answer{i}")
        original = archive.read_bytes()
        subprocess.run([vm, "pack", archive, binary], check=True, timeout=30)
        packed = binary.read_bytes()
        offset = len(packed) - (8 + 32 + 8)
        assert packed[-8:] == b"BIRAPP01" and packed[offset - len(raw_comb):offset] == raw_comb
        replay = subprocess.run([binary], input=b"35", cwd=recipient, env=env,
                                capture_output=True, timeout=30)
        assert (replay.returncode, replay.stdout, replay.stderr) == (0, b"42\n", b"")
        assert archive.read_bytes() == original

    before = capsule.read_bytes()
    same = subprocess.run([vm, "pack", capsule, capsule], capture_output=True, text=True, timeout=30)
    assert same.returncode == 1 and "input and output must differ" in same.stderr
    assert capsule.read_bytes() == before
    for invalid, diagnostic in [(required, "Hive declares external requirements"), (damaged, "checksum mismatch")]:
        prior = binary.read_bytes()
        rejected = subprocess.run([vm, "pack", invalid, binary], capture_output=True, text=True, timeout=30)
        assert rejected.returncode == 1 and diagnostic in rejected.stderr and not rejected.stdout
        assert binary.read_bytes() == prior


@pytest.mark.parametrize("frontend", ["b", "bvm"])
def test_self_contained_hive_cli_matches_the_two_step_build(tmp_path, frontend):
    vm = str(Path(native.engine()).resolve())
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "BVM": vm}
    cli = [sys.executable, "-m", "b_lang.cli"] if frontend == "b" else [vm]
    build = [*cli, "build", "invoice.bee", "--target", "hive", "--edition", "0.38"]
    src = tmp_path / "invoice.bee"
    src.write_text(
        'record Entry { amount_cents: Int, status: Text }\n'
        'let rows: List[Entry] = read_json(read_input())\n'
        'print total([row.amount_cents for row in rows where row.status == "settled"])\n'
    )
    def run(command, **kwargs):
        return subprocess.run(command, cwd=tmp_path, env=env, **kwargs)

    suffix = ".exe" if os.name == "nt" else ""
    direct = tmp_path / ("invoice" + suffix)
    packaged = tmp_path / ("two-step" + suffix)
    archive = tmp_path / "invoice.hive"
    run([*build, "--self-contained"], check=True, capture_output=True)
    assert direct.is_file() and not archive.exists()
    run(build, check=True, capture_output=True)
    run([vm, "pack", archive, packaged], check=True, capture_output=True)
    original = direct.read_bytes()
    assert original == packaged.read_bytes()
    for options, diagnostic in (
        (["--requires", "price service"], b"external requirements"),
        (["-o", "invoice.bee"], b"E_OUTPUT"),
    ):
        result = run([*build, "--self-contained", *options], capture_output=True)
        assert result.returncode and diagnostic in result.stderr, result.stderr
        assert direct.read_bytes() == original
    src.write_text('use py:math as m\nprint m.ceil(2.4)\n')
    assert run([*build, "--self-contained"], capture_output=True).returncode
    assert direct.read_bytes() == original
    for extra in (src, archive, packaged):
        extra.unlink()
    receiver = tmp_path / "receiver"
    receiver.mkdir()
    target = receiver / direct.name
    direct.rename(target)
    recipient_env = {"PATH": ""}
    if os.name == "nt":
        recipient_env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run([target], cwd=receiver, env=recipient_env, check=True, capture_output=True,
                            input=b'[{"amount_cents":125,"status":"settled"},{"amount_cents":50,"status":"pending"}]')
    assert result.stdout == b"125\n"
    assert list(receiver.iterdir()) == [target]

def test_verify_matches_the_saved_hive_fingerprint_and_checks_its_contents(tmp_path):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("print 42\n")
    old, new, hosted = (tmp_path / f"{name}.hive" for name in ("old", "new", "hosted"))
    build = [vm, "build", src, "--target", "hive", "--edition", "0.38"]
    subprocess.run([*build, "-o", old], check=True, timeout=30)
    subprocess.run([*build, "-o", hosted, "--requires", "rates service"], check=True, timeout=30)
    src.write_text("print 43\n")
    subprocess.run([*build, "-o", new], check=True, timeout=30)
    src.unlink()
    old_sha = hashlib.sha256(old.read_bytes()).hexdigest()
    hosted_sha = hashlib.sha256(hosted.read_bytes()).hexdigest()
    base = [vm, "verify"]
    scratch = tmp_path / "inspection-temp"
    scratch.mkdir()
    cache = tmp_path / "inspection-cache"
    env = {**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch), "BPACK_CACHE": str(cache)}

    def check(options, path, expected=None):
        before = path.read_bytes()
        result = subprocess.run([*base, *options, path], env=env, capture_output=True, text=True, timeout=30)
        assert not list(scratch.iterdir()) and not cache.exists()
        assert path.read_bytes() == before
        if expected is None:
            assert result.returncode == 0 and result.stdout.startswith("Verified"), result
        else:
            assert result.returncode == 1 and not result.stdout and expected in result.stderr, result

    check(["--expect-sha256", old_sha.upper(), "--no-declared-externals"], old)
    check([], new)  # A valid Hive is not necessarily the approved snapshot.
    check(["--expect-sha256", old_sha], new, "Hive SHA-256 mismatch")
    broken = tmp_path / "broken.hive"
    damaged = bytearray(old.read_bytes())
    damaged[2] ^= 1
    broken.write_bytes(damaged)
    check(["--expect-sha256", hashlib.sha256(damaged).hexdigest()], broken, "compact BIR checksum mismatch")
    check(["--allow-requirement", "rates service", "--expect-sha256", hosted_sha], hosted)
    check(["--expect-sha256", hosted_sha, "--no-declared-externals"], hosted, "not allowed")
    check(["--expect-sha256", "wrong"], old, "E_USAGE")
    check(["--expect-sha256", old_sha, "--expect-sha256", old_sha], old, "E_USAGE")


def test_standalone_inspection_does_not_execute_the_program(tmp_path):
    vm = native.engine()
    src = tmp_path / "must-not-run.bee"
    src.write_text("print 42\nlet n: Int = read_json(read_input())\nassert n > 0\n")
    binary = tmp_path / ("program.exe" if os.name == "nt" else "program")
    subprocess.run([vm, "build", src, "--edition", "0.38", "--target", "native", "-o", binary],
                   check=True, timeout=30)
    archive = src.with_suffix(".hive")
    subprocess.run([vm, "build", src, "--edition", "0.38", "--target", "hive", "-o", archive],
                   check=True, timeout=30)
    src.unlink()
    inspect = subprocess.check_output([vm, "inspect", "--standalone", binary], text=True, timeout=30)
    metadata = json.loads(inspect)
    assert metadata.pop("embedded_payload") is True
    assert metadata == json.loads(subprocess.check_output([vm, "inspect", archive], timeout=30))
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    result = subprocess.run([vm, "verify", "--standalone", "--expect-sha256", digest, binary],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and result.stdout.startswith("Verified") and not result.stderr, result
    rejected = subprocess.run([vm, "inspect", "--standalone", archive], capture_output=True,
                              text=True, timeout=30)
    assert rejected.returncode == 1 and not rejected.stdout and "not a supported standalone" in rejected.stderr


def test_recover_preserves_comb_after_losing_source_and_hive(tmp_path):
    import shutil
    vm = str(Path(native.engine()).resolve())
    src = tmp_path / "invoice.bee"
    src.write_text(
        "record Invoice { cents: Int }\n"
        "let rows: List[Invoice] = read_json(read_input())\n"
        "assert tally(rows) > 0\n"
        "print total([row.cents for row in rows])\n"
    )
    old_hive = tmp_path / "original.hive"
    saved = tmp_path / ("saved.exe" if os.name == "nt" else "saved")
    restored = tmp_path / "restored.hive"
    subprocess.run([vm, "build", src, "--target", "hive", "--edition", "0.38", "-o", old_hive], check=True)
    subprocess.run([vm, "pack", old_hive, saved], check=True)
    manifest = json.loads(subprocess.check_output([vm, "inspect", old_hive]))
    raw = zlib.decompress(old_hive.read_bytes()[6:], wbits=-15)
    src.unlink()
    old_hive.unlink()
    binary_digest = hashlib.sha256(saved.read_bytes()).hexdigest()
    cmd = [vm, "recover", saved, "-o", restored, "--expect-sha256", binary_digest]
    env = {"PATH": ""}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    subprocess.run(cmd, check=True, input=b"not JSON", cwd=tmp_path, env=env, timeout=30)
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == binary_digest
    assert json.loads(subprocess.check_output([vm, "inspect", restored])) == manifest
    restored_data = restored.read_bytes()
    assert zlib.decompress(restored_data[6:], wbits=-15) == raw
    for target in (saved, restored):
        args = [vm, "run", target] if target == restored else [target]
        received = subprocess.run(args, input=b'[{"cents":125},{"cents":48}]',
                                  check=True, capture_output=True, env=env)
        assert received.stdout == b"173\n"
    # A bad receipt, wrong artifact, and changed embedded payload leave prior output intact.
    damaged = tmp_path / "damaged"
    edited = bytearray(saved.read_bytes())
    edited[-49] ^= 1
    damaged.write_bytes(edited)
    for args, diagnostic in (
        ([*cmd[:-1], "0" * 64], b"SHA-256 mismatch"),
        ([vm, "recover", damaged, "-o", restored], b"embedded program checksum mismatch"),
        ([vm, "recover", restored, "-o", tmp_path / "other.hive"], b"not a supported standalone"),
    ):
        result = subprocess.run(args, capture_output=True, timeout=30)
        assert result.returncode and not result.stdout and diagnostic in result.stderr, result.stderr
        assert restored.read_bytes() == restored_data
    collision = tmp_path / "same.hive"
    shutil.copyfile(saved, collision)
    failed = subprocess.run([vm, "recover", collision, "-o", collision], capture_output=True)
    assert failed.returncode and b"output would overwrite" in failed.stderr, failed.stderr
    assert collision.read_bytes() == saved.read_bytes()


def test_new_recovery_cannot_replace_saved_outputs(tmp_path):
    import concurrent.futures
    import platform

    if sys.platform not in {"linux", "darwin", "win32"} or platform.machine().lower() not in {
        "x86_64", "amd64", "aarch64", "arm64"
    }:
        pytest.skip("exact executable snapshots need a supported 64-bit platform")
    vm = str(Path(native.engine()).resolve())
    src = tmp_path / "invoice.bee"
    src.write_text("print 173\n")
    suffix = ".exe" if os.name == "nt" else ""
    saved = tmp_path / ("saved" + suffix)
    subprocess.run([vm, "build", src, "--target", "hive", "--edition", "0.38",
                    "--self-contained", "-o", saved], check=True, timeout=30)
    src.unlink()
    binary = saved.read_bytes()
    receipt = hashlib.sha256(binary).hexdigest()
    isolated = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        isolated.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path),
                        TMP=str(tmp_path), TEMP=str(tmp_path))

    def run(*args):
        return subprocess.run([vm, *args], cwd=tmp_path, env=isolated,
                              capture_output=True, timeout=30)

    old_output = b"previous approved delivery"
    for extra in ([], ["--executable-snapshot", "--compress"]):
        destination = tmp_path / ("snapshot.hive" if extra else "portable.hive")
        command = ["recover", saved, "-o", destination, *extra, "--expect-sha256", receipt, "--new"]
        destination.write_bytes(old_output)
        unpinned = run("recover", saved, "-o", destination, *extra, "--new")
        assert unpinned.returncode and b"E_USAGE" in unpinned.stderr
        rejected = run(*command)
        assert rejected.returncode and b"recovery output already exists" in rejected.stderr, rejected
        assert destination.read_bytes() == old_output
        destination.unlink()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _: run(*command), range(2)))
        assert sorted(output.returncode for output in outcomes) == [0, 1], outcomes
        assert b"recovery output already exists" in next(o.stderr for o in outcomes if o.returncode)
        if not extra:
            assert run("run", destination).stdout == b"173\n"

    backup = tmp_path / "snapshot.hive"
    saved.unlink()
    backup_receipt = hashlib.sha256(backup.read_bytes()).hexdigest()
    output = tmp_path / ("restored" + suffix)
    command = ["export-native", backup, "-o", output, "--expect-sha256", backup_receipt, "--new"]
    output.write_bytes(old_output)
    rejected = run(*command)
    assert rejected.returncode and b"recovery output already exists" in rejected.stderr, rejected
    assert output.read_bytes() == old_output
    output.unlink()
    assert run(*command).returncode == 0
    assert output.read_bytes() == binary
    assert hashlib.sha256(backup.read_bytes()).hexdigest() == backup_receipt
    assert not list(tmp_path.glob(".bee-recover-*"))
    assert not list(tmp_path.glob(".bee-export-native-*"))
    assert not (tmp_path / "cache").exists()


def test_exact_platform_snapshot_keeps_the_older_engine_and_program(tmp_path):
    import platform
    from zipfile import ZIP_DEFLATED, ZipFile

    arches = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
    arch = arches.get(platform.machine().lower())
    host = {"linux": "linux", "win32": "windows", "darwin": "darwin"}.get(sys.platform)
    if not host or not arch:
        pytest.skip("exact executable snapshots need a supported 64-bit platform")
    suffix = ".exe" if host == "windows" else ""
    vm = str(Path(native.engine()).resolve())
    src = tmp_path / "historical.bee"
    src.write_text("let values: List[Int] = read_json(read_input())\nprint total(values)\n")
    compact = tmp_path / "original.hive"
    saved = tmp_path / ("original" + suffix)
    subprocess.run([vm, "build", src, "--target", "hive", "--edition", "0.38", "-o", compact], check=True)
    subprocess.run([vm, "pack", compact, saved], check=True)
    src.unlink()
    compact.unlink()

    original = saved.read_bytes()
    receipt = hashlib.sha256(original).hexdigest()
    saved.chmod(0o600)  # Backup creation is inspection, not execution.
    wrapped = tmp_path / "backup.hive"
    isolated = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if host == "windows":
        isolated.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path),
                        TMP=str(tmp_path), TEMP=str(tmp_path))
    base = [vm, "recover", saved, "-o", wrapped]
    wrong_mode = subprocess.run([*base, "--native-snapshot"], cwd=tmp_path, env=isolated,
                                capture_output=True, timeout=30)
    assert wrong_mode.returncode and not wrapped.exists()
    precise = [*base, "--executable-snapshot", "--compress", "--expect-sha256"]
    wrong_receipt = subprocess.run([*precise, "0" * 64], cwd=tmp_path, env=isolated,
                                   capture_output=True, timeout=30)
    assert wrong_receipt.returncode and b"SHA-256 mismatch" in wrong_receipt.stderr and not wrapped.exists()
    subprocess.run([*precise, receipt], cwd=tmp_path, env=isolated, check=True, timeout=30)
    saved.unlink()

    requirement = f"A compatible {host}/{arch} system ABI"
    with ZipFile(wrapped) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        assert manifest["edition"] == "0.38"
        assert manifest["external_requirements"] == [requirement]
        assert manifest["targets"][0]["arch"] == arch
        assert manifest["targets"][0]["os"] == host
        assert manifest["targets"][0]["entry"] == "app" + suffix
        member = f"blobs/{receipt}"
        assert archive.read(member) == original
        assert archive.getinfo(member).compress_type == ZIP_DEFLATED

    restored = tmp_path / ("restored" + suffix)
    digest = hashlib.sha256(wrapped.read_bytes()).hexdigest()
    export = [vm, "export-native", wrapped, "-o", restored, "--expect-sha256"]
    subprocess.run([*export, digest], cwd=tmp_path, env=isolated, check=True, timeout=30)
    assert restored.read_bytes() == original

    # Compare the embedded program as well as the enclosing engine.
    src.write_text("let values: List[Int] = read_json(read_input())\nprint total(values) + 1\n")
    revised = tmp_path / ("revised" + suffix)
    revised_hive = tmp_path / "revised.hive"
    subprocess.run([vm, "build", src, "--target", "hive", "--edition", "0.38",
                    "--self-contained", "-o", revised], check=True, timeout=30)
    subprocess.run([vm, "recover", revised, "-o", revised_hive, "--executable-snapshot"],
                   cwd=tmp_path, env=isolated, check=True, timeout=30)
    src.unlink()
    revised.unlink()
    pair = subprocess.run(
        [vm, "diff-hive", "--embedded-native", "--require-same", "--expect-before-sha256", digest,
         "--expect-after-sha256", hashlib.sha256(revised_hive.read_bytes()).hexdigest(),
         wrapped, revised_hive], cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
    assert pair.returncode == 3 and not pair.stderr
    inner, = json.loads(pair.stdout)["embedded_native"]["targets"]
    assert (inner["os"], inner["arch"], inner["status"]) == (host, arch, "changed")
    changed, = inner["files"]
    assert changed["path"] == "program.bir" and changed["before"]["sha256"] != changed["after"]["sha256"]

    wrong_arch = tmp_path / "wrong-arch.hive"
    manifest["targets"][0]["arch"] = "arm64" if arch == "amd64" else "amd64"
    with ZipFile(wrong_arch, "w") as archive:
        archive.writestr("bpack.json", json.dumps(manifest))
        archive.writestr(f"blobs/{receipt}", original)
    rejected = subprocess.run([vm, "export-native", wrong_arch, "-o", restored], cwd=tmp_path,
                              env=isolated, capture_output=True, timeout=30)
    assert rejected.returncode and b"metadata differs" in rejected.stderr
    assert restored.read_bytes() == original

    for command in ([restored], [vm, "run", wrapped]):
        run = subprocess.run(command, input=b"[9007199254740993,17]", cwd=tmp_path,
                             env=isolated, capture_output=True, timeout=30)
        assert (run.returncode, run.stdout, run.stderr) == (0, b"9007199254741010\n", b""), run

    # Keep only the selected ABI if the recovered executable confirms it.
    # An unselected member need not execute on this machine.
    combined = tmp_path / "combined.hive"
    with ZipFile(wrapped) as archive:
        manifest = json.loads(archive.read("bpack.json"))
    other_arch = "arm64" if arch == "amd64" else "amd64"
    other_requirement = f"A compatible {host}/{other_arch} system ABI"
    manifest["targets"].append({**manifest["targets"][0], "arch": other_arch})
    cross_host = "darwin" if host == "windows" else "windows"
    cross_entry = "app.exe" if cross_host == "windows" else "app"
    selected_file = manifest["targets"][0]["files"][0]
    manifest["targets"].append({
        **manifest["targets"][0], "os": cross_host, "entry": cross_entry,
        "files": [{**selected_file, "path": cross_entry}],
    })
    all_requirements = [requirement, other_requirement, f"A compatible {cross_host}/{arch} system ABI"]
    manifest["external_requirements"] = all_requirements
    with ZipFile(combined, "w") as archive:
        archive.writestr("bpack.json", json.dumps(manifest))
        archive.writestr(f"blobs/{receipt}", original)
    combined_digest = hashlib.sha256(combined.read_bytes()).hexdigest()
    for os_name, chosen, requirements in (
        (host, arch, [requirement]), (host, other_arch, all_requirements),
        (cross_host, arch, all_requirements),
    ):
        sliced = tmp_path / f"{os_name}-{chosen}.hive"
        subprocess.run([vm, "slice-hive", "--target", f"{os_name}/{chosen}",
                        "--expect-sha256", combined_digest, combined, "-o", sliced],
                       cwd=tmp_path, env=isolated, check=True, timeout=30)
        with ZipFile(sliced) as archive:
            selected = json.loads(archive.read("bpack.json"))
            assert [(target["os"], target["arch"]) for target in selected["targets"]] == [(os_name, chosen)]
            assert selected["external_requirements"] == requirements
            assert archive.read(f"blobs/{receipt}") == original
        if os_name == host and chosen == arch:
            subprocess.run([vm, "verify", "--allow-requirement", requirement, sliced],
                           cwd=tmp_path, env=isolated, check=True, timeout=30)
            outcome = subprocess.run([vm, "run", sliced], input=b"[9007199254740993,17]", cwd=tmp_path,
                                     env=isolated, capture_output=True, timeout=30)
            assert (outcome.returncode, outcome.stdout, outcome.stderr) == (0, b"9007199254741010\n", b"")

    direct = tmp_path / ("direct" + suffix)
    command = [vm, "export-native", combined, "-o", direct, "--target"]
    for platform_name, pin, expected_error in (
        (f"{host}/{arch}", "0" * 64, b"SHA-256 mismatch"),
        (f"{cross_host}/{arch}", combined_digest, b"metadata differs"),
        (f"{host}/{other_arch}", combined_digest, b"metadata differs"),
        ("any/any", combined_digest, b"E_USAGE"),
    ):
        rejected = subprocess.run([*command, platform_name, "--expect-sha256", pin],
                                  cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
        assert rejected.returncode and not direct.exists() and expected_error in rejected.stderr, rejected

    selected = [*command, f"{host}/{arch}", "--expect-sha256", combined_digest]
    missing_pin = subprocess.run(selected[:-2], cwd=tmp_path, env=isolated,
                                 capture_output=True, timeout=30)
    assert missing_pin.returncode and b"E_USAGE" in missing_pin.stderr and not direct.exists()
    subprocess.run(selected, cwd=tmp_path, env=isolated, check=True, timeout=30)
    assert direct.read_bytes() == original
    duplicate = subprocess.run(selected, cwd=tmp_path, env=isolated,
                               capture_output=True, timeout=30)
    assert duplicate.returncode and direct.read_bytes() == original
    assert hashlib.sha256(combined.read_bytes()).hexdigest() == combined_digest

    external = tmp_path / "external.hive"
    manifest["external_requirements"] = [*all_requirements, "A licensed report provider"]
    with ZipFile(external, "w") as archive:
        archive.writestr("bpack.json", json.dumps(manifest))
        archive.writestr(f"blobs/{receipt}", original)
    rejected_dest = tmp_path / ("rejected" + suffix)
    rejected = subprocess.run(
        [vm, "export-native", external, "-o", rejected_dest, "--target", f"{host}/{arch}",
         "--expect-sha256", hashlib.sha256(external.read_bytes()).hexdigest()],
        cwd=tmp_path, env=isolated, capture_output=True, timeout=30,
    )
    assert rejected.returncode and b"only its platform ABIs" in rejected.stderr and not rejected_dest.exists()

    verify_all = [vm, "verify", "--embedded-native"]
    no_pin = subprocess.run([*verify_all, combined], cwd=tmp_path, env=isolated,
                            capture_output=True, timeout=30)
    assert no_pin.returncode and not no_pin.stdout and b"requires --expect-sha256" in no_pin.stderr
    # The first member is valid and the second claims the wrong processor.
    # Whole-archive verification must not report partial success.
    wrong_target = subprocess.run([*verify_all, "--expect-sha256", combined_digest, combined],
                                  cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
    assert wrong_target.returncode and not wrong_target.stdout
    assert f"{host}/{other_arch}:".encode() in wrong_target.stderr
    assert b"metadata differs" in wrong_target.stderr
    assert hashlib.sha256(combined.read_bytes()).hexdigest() == combined_digest
    guarded = subprocess.run([*verify_all, "--expect-sha256", combined_digest,
                              "--allow-requirement", requirement, combined],
                             cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
    assert guarded.returncode and not guarded.stdout and other_requirement.encode() in guarded.stderr
    target = [*verify_all, "--target", f"{host}/{arch}"]
    good = subprocess.run([*target, "--expect-sha256", combined_digest, "--allow-requirement", requirement, combined],
                          cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
    assert good.returncode == 0 and not good.stderr
    assert good.stdout.startswith(f"Verified exact executable for {host}/{arch} ".encode())
    for args, message in (
        ([*target, combined], b"E_USAGE"),
        ([*target, "--expect-sha256", "0" * 64, combined], b"SHA-256 mismatch"),
        ([*target, "--expect-sha256", combined_digest, "--no-declared-externals", combined], requirement.encode()),
        ([*verify_all, "--target", f"{host}/{other_arch}", "--expect-sha256", combined_digest, combined], b"metadata differs"),
        ([*target, "--expect-sha256", hashlib.sha256(external.read_bytes()).hexdigest(), external], b"only its platform ABIs"),
    ):
        stopped = subprocess.run(args, cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
        assert stopped.returncode and not stopped.stdout and message in stopped.stderr, stopped
    refused = subprocess.run([*verify_all, "--expect-sha256", hashlib.sha256(external.read_bytes()).hexdigest(),
                              external], cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
    assert refused.returncode and not refused.stdout and b"only its platform ABIs" in refused.stderr
    unrelated = tmp_path / "unrelated.hive"
    with ZipFile(combined) as archive, ZipFile(unrelated, "w") as rewritten:
        for member in archive.namelist():
            rewritten.writestr(member, archive.read(member))
        rewritten.writestr("blobs/" + "a" * 64, b"not a declared executable")
    extra_pin = hashlib.sha256(unrelated.read_bytes()).hexdigest()
    refused = subprocess.run([*verify_all, "--expect-sha256", extra_pin, unrelated],
                             cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
    assert refused.returncode and not refused.stdout and b"outside the declared executables" in refused.stderr
    targeted = subprocess.run([*target, "--expect-sha256", extra_pin, unrelated],
                              cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
    assert targeted.returncode and not targeted.stdout and b"outside the declared executables" in targeted.stderr
    assert hashlib.sha256(combined.read_bytes()).hexdigest() == combined_digest
