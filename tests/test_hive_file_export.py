"""Recover a single receipt-pinned member with no launch or Hive cache."""
import hashlib
import json
import os
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

from b_lang import native


JAR = "jvm/providers/reporting/logic.jar"
MARKER = b"archived entry must not be executed\n"


def _archive(path, *, damaged=False):
    targets, blobs = [], {}
    for host, arch, payload in (("linux", "amd64", b"v1"), ("windows", "arm64", b"v2"),
                                ("linux", "arm", b"v3"), ("linux", "386", b"v4"),
                                ("linux", "ppc64le", b"v5")):
        files = []
        for member, data, executable in (("app", MARKER, True), (JAR, payload, False)):
            digest = hashlib.sha256(data).hexdigest()
            files.append(dict(path=member, sha256=digest, size=len(data), executable=executable))
            blobs[digest] = b"xx" if damaged and member == JAR else data
        targets.append(dict(os=host, arch=arch, entry="app", files=files))
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("bpack.json", json.dumps(dict(format="bpack", version=1, edition="0.38", targets=targets)))
        for digest, data in blobs.items():
            z.writestr("blobs/" + digest, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_export_hive_file_chooses_exact_target_without_launch(tmp_path):
    bvm = native.engine()
    hive = tmp_path / "report.hive"
    receipt = _archive(hive)
    cache = tmp_path / "never-created"
    env = {**os.environ, "BPACK_CACHE": str(cache)}

    def invoke(archive, digest, member, output, target="linux/amd64"):
        return subprocess.run([bvm, "export-hive-file", "--target", target, "--expect-sha256",
                               digest, archive, member, "-o", output],
                              env=env, capture_output=True, text=True, timeout=30)

    for target, expected in (("linux/amd64", b"v1"), ("windows/arm64", b"v2"),
                             ("linux/arm", b"v3"), ("linux/386", b"v4"), ("linux/ppc64le", b"v5")):
        out = tmp_path / (target.replace("/", "-") + ".jar")
        result = invoke(hive, receipt, JAR, out, target)
        assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
        assert out.read_bytes() == expected
        denied = invoke(hive, receipt, JAR, out)
        assert denied.returncode and "already exists" in denied.stderr
        assert out.read_bytes() == expected

    # A member marked executable in the archive is still recovered as data.
    entry = tmp_path / "app"
    assert invoke(hive, receipt, "app", entry).returncode == 0
    assert entry.read_bytes() == MARKER
    if os.name == "posix":
        assert not entry.stat().st_mode & 0o111

    uncommitted = tmp_path / "not-written"
    for digest, member, target, diagnostic in (
        ("0" * 64, JAR, "linux/amd64", "SHA-256 mismatch"),
        (receipt, JAR, "darwin/arm64", "no exact target"),
        (receipt, "jvm/providers/absent.jar", "linux/amd64", "not declared"),
        (receipt, "../escaped.jar", "linux/amd64", "E_USAGE"),
        (receipt, JAR, "linux/../arm", "E_USAGE"),
        (receipt, JAR, "linux/any", "E_USAGE"),
        (receipt, JAR, "any/arm", "E_USAGE"),
        (receipt, JAR, " linux/arm", "E_USAGE"),
    ):
        rejected = invoke(hive, digest, member, uncommitted, target)
        assert rejected.returncode and diagnostic in rejected.stderr, rejected
        assert not uncommitted.exists()
    rejected = invoke(hive, receipt, JAR, hive)
    assert rejected.returncode and "already exists" in rejected.stderr
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == receipt
    corrupt = tmp_path / "corrupt.hive"
    broken = invoke(corrupt, _archive(corrupt, damaged=True), JAR, uncommitted)
    assert broken.returncode and "checksum mismatch" in broken.stderr, broken
    assert not uncommitted.exists() and not cache.exists()
    assert not list(tmp_path.glob(".bee-export-file-*"))

def test_export_hive_file_can_read_exact_portable_zip_target(tmp_path):
    bvm = native.engine()
    hive, output = tmp_path / "portable.hive", tmp_path / "comb.json"
    payload = b'{"schema":"bir"}'
    fingerprint = hashlib.sha256(payload).hexdigest()
    target = dict(os="any", arch="any", entry="@bir", args=["program.bir"], files=[
        dict(path="program.bir", sha256=fingerprint, size=len(payload), executable=False),
    ])
    with ZipFile(hive, "w") as archive:
        archive.writestr("bpack.json", json.dumps(dict(
            format="bpack", version=1, edition="0.38", targets=[target])))
        archive.writestr("blobs/" + fingerprint, payload)
    digest = hashlib.sha256(hive.read_bytes()).hexdigest()
    result = subprocess.run([bvm, "export-hive-file", "--target", "any/any", "--expect-sha256",
                             digest, hive, "program.bir", "-o", output],
                            capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
    assert output.read_bytes() == payload


def test_export_file_from_receipt_pinned_standalone_native_program(tmp_path):
    bvm = native.engine()
    member = "native/libsqlite3.so"
    library = b"pinned native library bytes"
    fingerprint = hashlib.sha256(library).hexdigest()
    comb = b"unrelated payload: do not verify or run this program"
    comb_hash = hashlib.sha256(comb).hexdigest()
    target = dict(os="linux", arch="arm64", entry="@bir", args=["program.bir"], files=[
        dict(path=member, sha256=fingerprint, size=len(library), executable=False),
        dict(path="program.bir", sha256=comb_hash, size=len(comb), executable=False),
    ])
    executable = tmp_path / "ledger"
    # Enough ELF identification to verify the inner target without launching it.
    elf = bytearray(64)
    elf[:7] = b"\x7fELF\x02\x01\x01"
    elf[16:20] = b"\x02\x00\xb7\x00"  # ET_EXEC, EM_AARCH64
    executable.write_bytes(elf)
    with ZipFile(executable, "a", compression=ZIP_DEFLATED) as archive:
        archive.writestr("bpack.json", json.dumps(dict(
            format="bpack", version=1, edition="0.38", targets=[target],
            external_requirements=["A compatible linux/arm64 system ABI"])))
        archive.writestr("blobs/" + fingerprint, library)
        archive.writestr("blobs/" + comb_hash, bytes(len(comb)))
    with executable.open("ab") as output:
        output.write(b"BEEHV01\n")
    original = executable.read_bytes()
    receipt = hashlib.sha256(original).hexdigest()
    cache = tmp_path / "never-created"
    env = {**os.environ, "BPACK_CACHE": str(cache)}
    out = tmp_path / "recovered.so"

    def extract(path, digest, arch="arm64"):
        return subprocess.run([bvm, "export-hive-file", "--standalone", "--target", "linux/" + arch,
                               "--expect-sha256", digest, path, member, "-o", out],
                              env=env, capture_output=True, text=True, timeout=30)

    wrong_elf = tmp_path / "other-machine"
    wrong_elf.write_bytes(original[:18] + b"\x3e\x00" + original[20:])
    absent_trailer = tmp_path / "no-trailer"
    absent_trailer.write_bytes(original[:-8])
    for path, digest, arch, diagnostic in (
        (executable, "0" * 64, "arm64", "SHA-256 mismatch"),
        (executable, receipt, "amd64", "no exact target"),
        (wrong_elf, hashlib.sha256(wrong_elf.read_bytes()).hexdigest(), "arm64", "ELF does not match"),
        (absent_trailer, hashlib.sha256(absent_trailer.read_bytes()).hexdigest(), "arm64", "with embedded native libraries"),
    ):
        rejected = extract(path, digest, arch)
        assert rejected.returncode and diagnostic in rejected.stderr, rejected
        assert not out.exists()
    result = extract(executable, receipt)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
    assert out.read_bytes() == library and executable.read_bytes() == original
    assert not cache.exists()
    if os.name == "posix":
        assert not out.stat().st_mode & 0o111


def test_export_hive_files_is_exact_sorted_and_does_not_replace_outputs(tmp_path):
    bvm = native.engine()
    hive, output = tmp_path / "report.hive", tmp_path / "recovery.zip"
    receipt = _archive(hive)
    cache = tmp_path / "never-created"
    env = {**os.environ, "BPACK_CACHE": str(cache)}
    def invoke(archive, digest, outfile, *members, target="windows/arm64"):
        return subprocess.run([bvm, "export-hive-files", "--target", target, "--expect-sha256",
                               digest, archive, "-o", outfile, *members],
                              env=env, capture_output=True, text=True, timeout=30)

    result = invoke(hive, receipt, output, JAR, "app")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
    with ZipFile(output) as recovered:
        assert recovered.namelist() == ["app", JAR]
        assert recovered.read("app") == MARKER and recovered.read(JAR) == b"v2"
        assert recovered.getinfo("app").external_attr >> 16 & 0o777 == 0o555
        assert recovered.getinfo(JAR).external_attr >> 16 & 0o777 == 0o444
    same = tmp_path / "same.zip"
    assert not invoke(hive, receipt, same, "app", JAR).returncode
    saved = output.read_bytes()
    assert same.read_bytes() == saved
    assert invoke(hive, receipt, output, JAR).returncode and output.read_bytes() == saved
    broken = tmp_path / "damaged.hive"
    damaged = _archive(broken, damaged=True)
    no_output = tmp_path / "not-written.zip"
    for src, digest, members, target, diagnostic in (
        (hive, "0" * 64, ("app", JAR), "windows/arm64", "SHA-256 mismatch"),
        (hive, receipt, ("app", JAR), "darwin/arm64", "no exact target"),
        (hive, receipt, ("app", "missing"), "windows/arm64", "not declared"),
        (hive, receipt, ("app", "APP"), "windows/arm64", "duplicate recovery"),
        (hive, receipt, ("app", "App/child"), "windows/arm64", "file used as directory"),
        (hive, receipt, ("Folder/left", "folder/right"), "linux/amd64", "ambiguous recovery ZIP directories"),
        (hive, receipt, ("../outside",), "windows/arm64", "invalid recovery"),
        (hive, receipt, ("CON.txt",), "windows/arm64", "reserved recovery"),
        (broken, damaged, ("app", JAR), "windows/arm64", "checksum mismatch"),
    ):
        rejected = invoke(src, digest, no_output, *members, target=target)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected
        assert not no_output.exists()
    assert not list(tmp_path.glob(".bee-export-set-*")) and not cache.exists()
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == receipt

def test_export_hive_files_publishes_only_one_complete_zip(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    bvm = native.engine()
    hive, output = tmp_path / "report.hive", tmp_path / "once.zip"
    digest = _archive(hive)

    def invoke(arch):
        return subprocess.run([bvm, "export-hive-files", "--target", arch, "--expect-sha256",
                               digest, hive, "-o", output, "app", JAR],
                              capture_output=True, timeout=30)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(invoke, ("linux/amd64", "windows/arm64")))
    assert sum(x.returncode == 0 for x in results) == 1, results
    winner = results[0].returncode == 0
    with ZipFile(output) as verified:
        assert verified.read("app") == MARKER
        assert verified.read(JAR) == (b"v1" if winner else b"v2")
    assert not list(tmp_path.glob(".bee-export-set-*"))


def test_export_hive_files_recovers_native_members_from_standalone_or_nested(tmp_path):
    bvm = native.engine()
    wanted = {"native/logic.so": b"pinned library", "native/LICENSE": b"pinned license"}
    host, arch = "linux", "arm64"
    requirement = "A compatible linux/arm64 system ABI"

    def record(name, data, executable=False):
        return dict(path=name, sha256=hashlib.sha256(data).hexdigest(),
                    size=len(data), executable=executable)

    def put(z, target, records):
        z.writestr("bpack.json", json.dumps(dict(
            format="bpack", version=1, edition="0.38", targets=[target],
            external_requirements=[requirement])))
        for spec, data in records:
            z.writestr("blobs/" + spec["sha256"], data)

    # This ELF header is only a target identifier; it cannot start a program.
    standalone = tmp_path / "ledger"
    elf = bytearray(64)
    elf[:7] = b"\x7fELF\x02\x01\x01"
    elf[16:20] = b"\x02\x00\xb7\x00"
    standalone.write_bytes(elf)
    chosen = [(record(name, data, name.endswith(".so")), data) for name, data in wanted.items()]
    other = record("program.bir", b"unrelated payload")
    with ZipFile(standalone, "a", compression=ZIP_DEFLATED) as z:
        target = dict(os=host, arch=arch, entry="@bir", args=["program.bir"],
                      files=[other, *(spec for spec, _ in chosen)])
        # Not a selected member: its corrupt bytes must never be treated as valid or read by the export.
        put(z, target, [(other, bytes(other["size"])), *chosen])
    with standalone.open("ab") as out:
        out.write(b"BEEHV01\n")

    nested = tmp_path / "recovered.hive"
    body = standalone.read_bytes()
    item = record("app", body, True)
    with ZipFile(nested, "w", compression=ZIP_DEFLATED) as z:
        put(z, dict(os=host, arch=arch, entry="app", files=[item]), [(item, body)])

    cache = tmp_path / "never-created"
    env = {**os.environ, "BPACK_CACHE": str(cache)}
    for flag, source in (("--standalone", standalone), ("--embedded-native", nested)):
        original = source.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        out = tmp_path / (flag[2:] + ".zip")

        def batch(digest, platform, members):
            return subprocess.run(
                [bvm, "export-hive-files", flag, "--target", platform, "--expect-sha256",
                 digest, source, "-o", out, *members],
                capture_output=True, text=True, timeout=30, env=env,
            )

        for pin, platform, paths, message in (
            ("0" * 64, "linux/arm64", list(wanted), "SHA-256 mismatch"),
            (digest, "linux/amd64", list(wanted), "no exact target"),
            (digest, "linux/arm64", [*wanted, "missing"], "not declared"),
            (digest, "linux/arm64", [*wanted, "program.bir"], "checksum mismatch"),
        ):
            failed = batch(pin, platform, paths)
            assert failed.returncode and message.lower() in failed.stderr.lower(), failed
            assert not out.exists()
        result = batch(digest, "linux/arm64", list(wanted))
        assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
        with ZipFile(out) as z:
            assert z.namelist() == sorted(wanted)
            assert {name: z.read(name) for name in z.namelist()} == wanted
            assert (z.getinfo("native/logic.so").external_attr >> 16) & 0o111
            assert not (z.getinfo("native/LICENSE").external_attr >> 16) & 0o111
        assert source.read_bytes() == original and not cache.exists()


def test_batch_receipt_travels_with_selected_files(tmp_path):
    bvm = native.engine()
    source = tmp_path / "report.hive"
    pin = _archive(source)
    receipt = "BEE-RECOVERY.sha256"
    cache = tmp_path / "no-cache"
    env = {**os.environ, "PATH": "", "BPACK_CACHE": str(cache)}

    def export(path, digest, destination, *members):
        return subprocess.run(
            [bvm, "export-hive-files", "--with-receipt", "--target", "windows/arm64",
             "--expect-sha256", digest, path, "-o", destination, *members],
            env=env, capture_output=True, timeout=30,
        )

    one, two = tmp_path / "first.zip", tmp_path / "same.zip"
    assert not export(source, pin, one, "app", JAR).returncode
    assert not export(source, pin.upper(), two, JAR, "app").returncode
    assert one.read_bytes() == two.read_bytes()
    source.unlink()
    with ZipFile(one) as z:
        assert z.namelist() == ["app", JAR, receipt]
        header, version, original, target, *members = z.read(receipt).decode("ascii").splitlines()
        assert (header, version, original, target) == (
            "# Bee recovery v1", "# Source format: hive", f"# Source SHA-256: {pin}", "# Target: windows/arm64",
        )
        assert members == [f"{hashlib.sha256(z.read(name)).hexdigest()}  {name}" for name in ("app", JAR)]
    no_output = tmp_path / "bad.zip"
    broken = tmp_path / "broken.hive"
    broken_pin = _archive(broken, damaged=True)
    for digest, paths, message in (
        ("0" * 64, ("app",), b"SHA-256 mismatch"),
        (broken_pin, ("app", JAR), b"checksum mismatch"),
        (broken_pin, ("app", receipt.lower()), b"duplicate recovery ZIP member"),
    ):
        result = export(broken, digest, no_output, *paths)
        assert result.returncode and message in result.stderr, result
        assert not no_output.exists()
    assert not cache.exists()


def test_receipt_pinned_tree_recovers_all_target_members_without_launch(tmp_path):
    bvm = native.engine()
    archive, output = tmp_path / "release.hive", tmp_path / "tree.zip"
    members = {f"runtime/bin/member-{n}": f"body {n}".encode() for n in range(40)}
    all_files = {**members, "runtime-old/bin/member": b"unrelated", "app": MARKER}
    files = [dict(path=name, sha256=hashlib.sha256(data).hexdigest(), size=len(data),
                  executable=name.endswith("-2") or name == "app") for name, data in all_files.items()]
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("bpack.json", json.dumps(dict(format="bpack", version=1, edition="0.38",
                                                targets=[dict(os="linux", arch="amd64", entry="app", files=files)])))
        for item in files:
            z.writestr("blobs/" + item["sha256"], all_files[item["path"]])
    pin = hashlib.sha256(archive.read_bytes()).hexdigest()
    cache = tmp_path / "cache"
    env = {**os.environ, "BPACK_CACHE": str(cache)}

    def export(tree, digest, destination, *extra, target="linux/amd64"):
        return subprocess.run([bvm, "export-hive-files", "--with-receipt", "--tree", tree,
                               "--target", target, "--expect-sha256", digest, archive, "-o", destination, *extra],
                              env=env, capture_output=True, timeout=30)

    result = export("runtime", pin, output)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b""), result
    with ZipFile(output) as z:
        assert z.namelist() == sorted(members) + ["BEE-RECOVERY.sha256"]
        assert {name: z.read(name) for name in members} == members
        assert z.getinfo("runtime/bin/member-2").external_attr >> 16 & 0o777 == 0o555
        assert z.getinfo("runtime/bin/member-3").external_attr >> 16 & 0o777 == 0o444
        assert z.read("BEE-RECOVERY.sha256").count(b"  runtime/bin/member-") == len(members)
    again = tmp_path / "again.zip"
    assert export("runtime", pin, again).returncode == 0 and again.read_bytes() == output.read_bytes()
    assert export("runtime", pin, output).returncode != 0
    rejected = tmp_path / "rejected.zip"
    assert export("runtime", pin, rejected, "app").returncode
    assert export("runtime", pin, rejected, target="windows/arm64").returncode
    assert export("wrong", pin, rejected).returncode
    assert export("../runtime", pin, rejected).returncode
    assert export("runtime", "0" * 64, rejected).returncode
    assert not rejected.exists() and not cache.exists()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == pin
