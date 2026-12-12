"""One ordinary Bee CLI flow from type checks to native, sealed delivery."""
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "b_lang.cli"]


@pytest.mark.parametrize("prebuilt", [False, True], ids=["source", "prebuilt"])
def test_native_provider_check_build_and_run(tmp_path, prebuilt, monkeypatch):
    def unavailable(reason):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail(reason)
        pytest.skip(reason)

    machine = platform.machine()
    if platform.system() != "Linux" or machine not in ("x86_64", "aarch64"):
        unavailable("direct native fixture targets Linux x86-64 or ARM64")
    if prebuilt:
        supplied = os.environ.get("BEE_TEST_PREBUILT_NATIVE_ENGINE")
        if not supplied:
            pytest.skip("prebuilt distribution is tested when its CI artifact is available")
        tools = tmp_path / "tools"
        tools.mkdir()
        shutil.copy2(supplied, tools / "bvm-native")
        monkeypatch.setenv("PATH", str(tools))
        monkeypatch.delenv("BVM", raising=False)
        assert not shutil.which("go") and not shutil.which("cc") and not shutil.which("bvm")
    elif not shutil.which("go") or not shutil.which("cc"):
        unavailable("the normal Bee build needs Go and a C compiler")
    native = Path(f"/lib/{machine}-linux-gnu")
    if not all((native / name).is_file() for name in ("libz.so.1", "libm.so.6")):
        unavailable("fixture requires zlib and glibc libm")
    project = tmp_path / "project"
    project.mkdir()
    docs = Path("/usr/share/doc")
    copyright_files = [docs / name / "copyright" for name in ("zlib1g", "libc6")]
    if not all(path.is_file() for path in copyright_files):
        unavailable("fixture requires the license files for its shared libraries")
    (project / "licenses.txt").write_bytes(b"\n".join(path.read_bytes() for path in copyright_files))
    for alias, file, function, kind, arity in (
        ("compression", "libz.so.1", "zlibCompileFlags", "u64", 0),
        ("maths", "libm.so.6", "hypot", "f64", 2),
    ):
        shutil.copyfile(native / file, project / file)
        functions = [{"name": function, "symbol": function, "type": kind, "arity": arity}]
        if alias == "maths":
            functions += [
                {"name": "ldexp", "symbol": "ldexp", "type": "f64_f64_i32", "arity": 2},
                {"name": "jn", "symbol": "jn", "type": "f64_i32_f64", "arity": 2},
            ]
        (project / f"{alias}.json").write_text(json.dumps({
            "library": file, "license": "licenses.txt", "functions": functions,
        }))
    app = project / "app.bee"
    flags = ["--native-provider", "compression=compression.json", "--native-provider", "maths=maths.json"]
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "bee-cache"),
           "BPACK_CACHE": str(tmp_path / "run-cache")}
    env.pop("BVM", None)
    good = (
        "print maths.hypot(3.0, 4.0)\n"
        "print compression.zlibCompileFlags()\n"
        "print maths.ldexp(1.25, 3)\n"
        "print maths.jn(0, 0.0)\n"
    )
    app.write_text(good.replace("3.0", '"three"'))
    wrong = subprocess.run([*CLI, "check", app, *flags], cwd=project, env=env,
                           capture_output=True, text=True, timeout=120)
    assert wrong.returncode and "E_TYPE" in wrong.stderr, wrong.stderr
    for invalid in ("maths.ldexp(1.25, 3.5)", "maths.jn(0.5, 0.0)"):
        app.write_text(f"print {invalid}\n")
        rejected = subprocess.run([*CLI, "check", app, *flags], cwd=project, env=env,
                                  capture_output=True, text=True, timeout=60)
        assert rejected.returncode and "E_TYPE" in rejected.stderr, rejected.stderr
    kept = tmp_path / "existing.hive"
    kept.write_bytes(b"existing approved output")
    for expression, position in (
        ("maths.ldexp(1.25, 2147483647 + 1)", 2),
        ("maths.jn(-2147483649, 0.0)", 1),
    ):
        app.write_text(f"print {expression}\n")
        for action, extra in (("check", []), ("build", ["--target", "hive", "-o", kept])):
            problem = subprocess.run([*CLI, action, app, *flags, *extra], cwd=project, env=env,
                                     capture_output=True, timeout=60)
            assert problem.returncode == 1 and not problem.stdout, problem
            assert f"argument {position} does not fit i32".encode() in problem.stderr, problem
            assert kept.read_bytes() == b"existing approved output"
    app.write_text(good + "assert maths.hypot(3.0, 4.0) == 6.0\n")
    for action, extra in (
        ("check", []),
        ("build", ["--target", "hive", "-o", str(project / "strict.hive")]),
        ("build", ["--target", "hive", "--self-contained", "-o", str(project / "strict-app")]),
    ):
        rejected = subprocess.run([*CLI, action, app, *flags, "--strict", *extra],
                                  cwd=project, env=env, capture_output=True, text=True, timeout=60)
        assert rejected.returncode and "E_STRICT_UNSUPPORTED" in rejected.stderr, rejected.stderr
    assert not (project / "strict.hive").exists()
    assert not (project / "strict-app").exists()
    app.write_text(good)
    checked = subprocess.run([*CLI, "check", app, *flags], cwd=project, env=env,
                             capture_output=True, text=True, check=True, timeout=60)
    assert "Checked" in checked.stdout
    assert not (project / "app.hive").exists()
    assert not (project / "app").exists()
    hive = tmp_path / "sealed.hive"
    exe = tmp_path / "standalone"
    common = [*CLI, "build", app, "--target", "hive", *flags]
    jvm = subprocess.run([*common, "--jvm-runtime", "runtime", "-o", hive],
                         cwd=project, env=env, capture_output=True, text=True, timeout=60)
    assert jvm.returncode and "--jvm-runtime cannot be used with --native-provider" in jvm.stderr
    assert not hive.exists()
    subprocess.run([*common, "-o", hive], cwd=project, env=env, check=True, timeout=60)
    subprocess.run([*common, "--self-contained", "-o", exe], cwd=project, env=env, check=True, timeout=60)
    overflow = tmp_path / "overflow"
    app.write_text("let exponent: Int = read_json(read_input())\nprint maths.ldexp(1.25, exponent)\n")
    subprocess.run([*common, "--self-contained", "-o", overflow], cwd=project, env=env, check=True, timeout=60)
    shutil.rmtree(project)
    ordinary = subprocess.check_output([*CLI, "run", hive], cwd=tmp_path, env=env, text=True, timeout=120)
    standalone = subprocess.check_output([exe], cwd=tmp_path, text=True, timeout=60,
                                         env={"PATH": "", "BPACK_CACHE": str(tmp_path / "standalone-cache")})
    assert ordinary == standalone
    assert ordinary.splitlines()[0] == "5.0"
    assert int(ordinary.splitlines()[1]) > 0
    assert ordinary.splitlines()[2:] == ["10.0", "1.0"]
    clean = {"PATH": "", "BPACK_CACHE": str(tmp_path / "overflow-cache")}
    assert subprocess.check_output([overflow], input="3", cwd=tmp_path, env=clean,
                                   text=True, timeout=30) == "10.0\n"
    bad_number = subprocess.run([overflow], input="2147483648", cwd=tmp_path, env=clean,
                                capture_output=True, text=True, timeout=30)
    assert bad_number.returncode == 1 and not bad_number.stdout
    assert "argument does not fit i32" in bad_number.stderr

    from b_lang import native
    if prebuilt:
        assert Path(native.engine()).resolve() == (tools / "bvm-native").resolve()
        assert Path(native.engine(cabi=True)).resolve() == (tools / "bvm-native").resolve()
    vm = Path(native.engine()).resolve()
    recovered = tmp_path / "recovered.hive"
    exact = exe.read_bytes()
    receipt = hashlib.sha256(exact).hexdigest()
    exe.chmod(0o600)  # Recovering is inspection, not execution.
    command = [vm, "recover", exe, "-o", recovered, "--native-snapshot", "--expect-sha256"]
    isolated = {"PATH": "", "BPACK_CACHE": str(tmp_path / "restore-cache")}
    subprocess.run([*command, receipt], cwd=tmp_path, env=isolated, check=True, timeout=60)
    with ZipFile(recovered) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        assert archive.read(f"blobs/{receipt}") == exact
        requirement, = manifest["external_requirements"]
    before = recovered.read_bytes()
    wrong = subprocess.run([*command, "0" * 64], cwd=tmp_path, env=isolated,
                           capture_output=True, timeout=60)
    assert wrong.returncode and b"SHA-256 mismatch" in wrong.stderr and recovered.read_bytes() == before
    compressed = tmp_path / "compressed.hive"
    wrong_flag = subprocess.run([vm, "recover", exe, "-o", compressed, "--compress"],
                                cwd=tmp_path, env=isolated, capture_output=True, timeout=60)
    assert wrong_flag.returncode == 1 and not compressed.exists()
    compressed_command = [vm, "recover", exe, "-o", compressed, "--native-snapshot", "--compress", "--expect-sha256"]
    wrong_pin = subprocess.run([*compressed_command, "0" * 64],
                               cwd=tmp_path, env=isolated, capture_output=True, timeout=60)
    assert wrong_pin.returncode == 1 and b"SHA-256 mismatch" in wrong_pin.stderr and not compressed.exists()
    subprocess.run([*compressed_command, receipt], cwd=tmp_path, env=isolated, check=True, timeout=60)
    with ZipFile(compressed) as archive:
        assert archive.getinfo(f"blobs/{receipt}").compress_type == ZIP_DEFLATED
        assert archive.read(f"blobs/{receipt}") == exact
        assert json.loads(archive.read("bpack.json")) == manifest
    assert compressed.stat().st_size < recovered.stat().st_size
    # A restore into a new path must not overwrite an established backup.
    previous = compressed.read_bytes()
    collision = subprocess.run([*compressed_command, receipt, "--new"], cwd=tmp_path, env=isolated,
                               capture_output=True, timeout=60)
    assert collision.returncode and b"recovery output already exists" in collision.stderr
    assert compressed.read_bytes() == previous
    subprocess.run([vm, "diff-hive", "--require-same", "--embedded-native", recovered, compressed],
                   cwd=tmp_path, env=isolated, check=True, timeout=60)
    restored_compressed = tmp_path / "restored-compressed"
    subprocess.run([vm, "export-native", compressed, "-o", restored_compressed, "--expect-sha256",
                    hashlib.sha256(compressed.read_bytes()).hexdigest()],
                   cwd=tmp_path, env=isolated, check=True, timeout=60)
    assert restored_compressed.read_bytes() == exact
    receipt_for_snapshot = hashlib.sha256(compressed.read_bytes()).hexdigest()
    verify = [vm, "verify", "--embedded-native", "--allow-requirement", requirement,
              "--expect-sha256", receipt_for_snapshot, compressed]
    verified = subprocess.run(verify, cwd=tmp_path, env=isolated, capture_output=True, timeout=60)
    assert (verified.returncode, verified.stderr) == (0, b""), verified
    assert b"Verified exact executable" in verified.stdout
    incorrect_pin = subprocess.run([*verify[:-2], "0" * 64, compressed], cwd=tmp_path,
                                   env=isolated, capture_output=True, timeout=60)
    assert incorrect_pin.returncode and not incorrect_pin.stdout and b"SHA-256 mismatch" in incorrect_pin.stderr
    assert subprocess.check_output([restored_compressed], cwd=tmp_path, env=isolated, text=True, timeout=60) == ordinary
    hive.unlink()
    exe.unlink()
    subprocess.run([vm, "verify", "--allow-requirement", requirement, recovered],
                   cwd=tmp_path, env=isolated, check=True, timeout=60)
    assert subprocess.check_output([vm, "run", recovered], cwd=tmp_path,
                                   env=isolated, text=True, timeout=60) == ordinary

    restored_app = tmp_path / "restored-app"
    restored_app.write_bytes(b"existing output")
    export = [vm, "export-native", recovered, "-o", restored_app]
    wrong_receipt = subprocess.run([*export, "--expect-sha256", "0" * 64], cwd=tmp_path, env=isolated,
                                   capture_output=True, timeout=60)
    assert wrong_receipt.returncode and b"SHA-256 mismatch" in wrong_receipt.stderr
    assert restored_app.read_bytes() == b"existing output"
    same_file = subprocess.run([vm, "export-native", recovered, "-o", recovered], cwd=tmp_path,
                               env=isolated, capture_output=True, timeout=60)
    assert same_file.returncode and recovered.read_bytes() == before
    for tamper, diagnostic in (("architecture", b"metadata differs"), ("corruption", b"checksum")):
        altered = tmp_path / (tamper + ".hive")
        copy = json.loads(json.dumps(manifest))
        if tamper == "architecture":
            copy["targets"][0]["arch"] = "arm64" if machine == "x86_64" else "amd64"
        with ZipFile(altered, "w") as archive:
            archive.writestr("bpack.json", json.dumps(copy))
            archive.writestr(f"blobs/{receipt}", (b"!" + exact[1:]) if tamper == "corruption" else exact)
        failed = subprocess.run([vm, "export-native", altered, "-o", restored_app], cwd=tmp_path,
                                env=isolated, capture_output=True, timeout=60)
        assert failed.returncode and diagnostic in failed.stderr, failed
        assert restored_app.read_bytes() == b"existing output"
        pinned = hashlib.sha256(altered.read_bytes()).hexdigest()
        deep = subprocess.run([vm, "verify", "--embedded-native", "--expect-sha256", pinned, altered],
                              cwd=tmp_path, env=isolated, capture_output=True, timeout=60)
        assert deep.returncode and not deep.stdout and diagnostic in deep.stderr, deep
    subprocess.run([*export, "--expect-sha256", hashlib.sha256(before).hexdigest()], cwd=tmp_path,
                   env=isolated, check=True, timeout=60)
    assert restored_app.read_bytes() == exact
    recovered.unlink()
    assert subprocess.check_output([restored_app], cwd=tmp_path, env=isolated,
                                   text=True, timeout=60) == ordinary


@pytest.mark.skipif(platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64"),
                    reason="native examples require supported Linux")
def test_native_example_rejects_replacement_before_publication(tmp_path):
    if not shutil.which("go") or not shutil.which("cc"):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("the normal Bee build needs Go and a C compiler")
        pytest.skip("the normal Bee build needs Go and a C compiler")
    project = tmp_path / "project"
    project.mkdir()
    (project / "LICENSE").write_text("Local test fixture.\n")
    (project / "provider.json").write_text(json.dumps({
        "library": "libtariff.so", "license": "LICENSE",
        "dependencies": [{"library": "libbee_probe_dep.so", "license": "LICENSE"}],
        "functions": [{"name": "vat", "symbol": "vat", "type": "f64", "arity": 1}],
    }))
    (project / "app.bee").write_text(
        'import "./helper.bee" as helper\nprint "main entry"\nprint helper.result()\nprint tariff.vat(100.0)\n'
    )
    helper = project / "helper.bee"
    helper_source = 'import "./leaf.bee" as leaf\nfn result() -> Int = 1\n'
    helper.write_text(helper_source)
    leaf = project / "leaf.bee"
    leaf.write_text("fn value() -> Int = 1\n")
    examples_file = project / "expected.bee"
    contracts = ("example tariff.vat(100.0) == 25.0\n"
                 "example tariff.vat(-100.0) == -25.0001 within 0.001\n")
    examples_file.write_text(contracts)
    module = project / "libtariff.so"
    marker = tmp_path / "provider-ran"
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "bee-cache"),
           "BPACK_CACHE": str(tmp_path / "hive-cache"), "BEE_TEST_MARKER": str(marker)}
    env.pop("BVM", None)

    (project / "dependency.c").write_text("double normalize(double x) { return x; }\n")
    subprocess.run(["cc", "-shared", "-fPIC", "-Wl,-soname,libbee_probe_dep.so",
                    "-o", "libbee_probe_dep.so", "dependency.c"], cwd=project, check=True, timeout=30)

    def candidate(rate, revision):
        (project / "tariff.c").write_text(f"""
#include <stdio.h>
#include <stdlib.h>
extern double normalize(double);
double vat(double x) {{
    static int calls = 0;
    if (calls++ != 0) return -999.0;
    const char *path = getenv("BEE_TEST_MARKER");
    if (path) {{
        FILE *marker = fopen(path, "w");
        if (marker) fclose(marker);
    }}
    return normalize(x) * {rate};
}}
int revision(void) {{ return {revision}; }}
""")
        subprocess.run(["cc", "-shared", "-fPIC", "-o", str(module), "tariff.c",
                        "-L.", "-lbee_probe_dep"], cwd=project, check=True, timeout=30)

    def call(action, *args, checked=True, examples=True):
        command = [*CLI, action, "app.bee", "--native-provider", "tariff=provider.json", *args]
        if examples:
            command.extend(["--native-examples", "expected.bee"])
        result = subprocess.run(command, cwd=project, env=env, text=True, capture_output=True,
                                timeout=120)
        if checked:
            assert result.returncode == 0, result.stderr
        return result

    candidate(0.25, 1)
    call("check", examples=False)
    assert not marker.exists()
    examples_file.write_text(contracts + "print 1\n")
    invalid = call("check", checked=False)
    assert invalid.returncode and "expected \"example\"" in invalid.stderr
    assert not marker.exists()
    examples_file.write_text(contracts)
    assert "main entry" not in call("check", "--native-example-jobs", "4").stdout
    assert marker.exists()
    outputs = [(["--target", "hive"], tmp_path / "old.hive"),
               (["--target", "hive", "--self-contained"], tmp_path / "old-app")]
    for flags, output in outputs:
        assert "main entry" not in call("build", *flags, "-o", output).stdout
    original = [output.read_bytes() for _, output in outputs]
    from b_lang import native
    recovered = tmp_path / "recovered-old.hive"
    vm = Path(native.engine()).resolve()
    subprocess.run([vm, "recover", outputs[1][1], "-o", recovered, "--native-snapshot"],
                   cwd=tmp_path, env=env, check=True, timeout=60)
    with ZipFile(recovered) as snapshot:
        snapshot_manifest = json.loads(snapshot.read("bpack.json"))
        member = "blobs/" + snapshot_manifest["targets"][0]["files"][0]["sha256"]
    rejected_out = tmp_path / "invalid-update.hive"
    for alteration, message in (("checksum", "checksum"), ("metadata", "metadata differs")):
        bad_snapshot = tmp_path / (alteration + ".hive")
        copy = json.loads(json.dumps(snapshot_manifest))
        if alteration == "metadata":
            copy["external_requirements"].append("an unrelated launcher")
        with ZipFile(bad_snapshot, "w") as archive:
            archive.writestr("bpack.json", json.dumps(copy))
            archive.writestr(member, original[1] if alteration == "metadata" else b"!" + original[1][1:])
        marker.unlink(missing_ok=True)
        invalid = call("build", "--target", "hive", "--native-baseline", bad_snapshot,
                       "-o", rejected_out, checked=False, examples=False)
        assert invalid.returncode and "E_NATIVE_BASELINE" in invalid.stderr and message in invalid.stderr
        assert not marker.exists() and not rejected_out.exists()
    source = project / "app.bee"
    accepted_source = source.read_bytes()
    legacy = tmp_path / "legacy.hive"
    call("build", "--target", "hive", "-o", legacy, examples=False)

    snapshot_bytes = recovered.read_bytes()
    receipt = hashlib.sha256(snapshot_bytes).hexdigest()
    before = set(project.iterdir())
    preflight = ("--native-baseline", recovered, "--native-baseline-sha256", receipt)
    accepted = call("check", *preflight, examples=False)
    assert "no Hive written" in accepted.stdout and "main entry" not in accepted.stdout
    edited = call("check", *preflight, checked=False)
    assert edited.returncode and "sealed examples" in edited.stderr
    marker.unlink(missing_ok=True)
    wrong = call("check", "--native-baseline", recovered, "--native-baseline-sha256", "0" * 64,
                 checked=False, examples=False)
    assert wrong.returncode and "SHA-256 mismatch" in wrong.stderr and not marker.exists()
    assert set(project.iterdir()) == before

    candidate(0.12, 2)
    blocked = call("check", *preflight, checked=False, examples=False)
    assert blocked.returncode == 1 and "E_LIBRARY_BEHAVIOR" in blocked.stderr
    assert "25.0" in blocked.stderr and "12.0" in blocked.stderr
    assert set(project.iterdir()) == before and recovered.read_bytes() == snapshot_bytes
    assert call("check", examples=False).returncode == 0
    failed = call("check", "--native-example-jobs", "4", checked=False)
    assert failed.returncode and "E_LIBRARY_BEHAVIOR" in failed.stderr, failed.stderr
    assert "tariff.vat(100.0) == 25.0" in failed.stderr and "12.0" in failed.stderr
    for (flags, output), old in zip(outputs, original):
        failed = call("build", *flags, "-o", output, checked=False)
        assert failed.returncode and "E_LIBRARY_BEHAVIOR" in failed.stderr, failed.stderr
        assert "main entry" not in failed.stdout
        assert output.read_bytes() == old

    rejected_digest_path = tmp_path / "digest-rejected.hive"
    marker.unlink(missing_ok=True)
    bad_digest = call("build", "--target", "hive", "--native-baseline", recovered,
                      "--native-baseline-sha256", "0" * 64, "-o", rejected_digest_path,
                      checked=False, examples=False)
    assert bad_digest.returncode == 1 and "SHA-256 mismatch" in bad_digest.stderr
    assert not marker.exists() and not rejected_digest_path.exists()
    digest = hashlib.sha256(recovered.read_bytes()).hexdigest().upper()
    unchanged_receipt = call("build", "--target", "hive", "--native-baseline", recovered,
                             "--native-baseline-sha256", digest, "-o", rejected_digest_path,
                             checked=False, examples=False)
    assert unchanged_receipt.returncode == 1 and "E_LIBRARY_BEHAVIOR" in unchanged_receipt.stderr
    assert not rejected_digest_path.exists()
    for (flags, output), old in zip(outputs, original):
        examples_file.write_text("example tariff.vat(100.0) == 12.0\n")
        new = output.with_name("next-" + output.name)
        args = [*flags, "--native-baseline", output, "-o", new]
        edited = call("build", *args, checked=False)
        assert edited.returncode and "sealed examples" in edited.stderr
        examples_file.unlink(missing_ok=True)
        absent = call("build", *args, checked=False, examples=False)
        assert absent.returncode and "E_LIBRARY_BEHAVIOR" in absent.stderr, absent.stderr
        assert "25.0" in absent.stderr and "12.0" in absent.stderr
        assert not new.exists() and output.read_bytes() == old
    tampered = tmp_path / "tampered.hive"
    with ZipFile(outputs[0][1]) as old, ZipFile(tampered, "w") as archive:
        manifest = json.loads(old.read("bpack.json"))
        row = next(r for r in manifest["targets"][0]["files"] if r["path"] == "native-contract/v1.json")
        member = "blobs/" + row["sha256"]
        for info in old.infolist():
            data = old.read(info)
            if info.filename == member:
                data = data.replace(base64.b64encode(contracts.encode()),
                                    base64.b64encode(contracts.replace("25.0", "12.0").encode()))
            archive.writestr(info, data)
    rejected_tampered = call("build", "--target", "hive", "--native-baseline", tampered,
                             "-o", tmp_path / "no.hive", checked=False, examples=False)
    assert rejected_tampered.returncode and "checksum mismatch" in rejected_tampered.stderr
    source.write_bytes(accepted_source + b'print "changed"\n')
    new = tmp_path / "compatible"
    args = ["--target", "hive", "--self-contained", "--native-baseline", outputs[1][1], "-o", new]
    changed = call("build", *args, checked=False, examples=False)
    assert changed.returncode and "source differs" in changed.stderr
    source.write_bytes(accepted_source)
    rejected_legacy = call("build", "--target", "hive", "--native-baseline", legacy,
                           "-o", tmp_path / "no.hive", checked=False, examples=False)
    assert rejected_legacy.returncode and "no sealed native examples" in rejected_legacy.stderr
    candidate(0.25, 3)
    marker.unlink(missing_ok=True)
    leaf.write_text("fn value() -> Int = 999\n")
    changed_import = call("build", *args, checked=False, examples=False)
    assert changed_import.returncode and "source differs" in changed_import.stderr
    assert not marker.exists() and not new.exists()
    leaf.write_text("fn value() -> Int = 1\n")
    helper.write_text(helper_source.replace(" = 1", " = 2"))
    changed_helper = call("build", *args, checked=False, examples=False)
    assert changed_helper.returncode and "source differs" in changed_helper.stderr
    assert not marker.exists() and not new.exists()
    helper.write_text(helper_source)
    moved = project.with_name("relocated")
    project.rename(moved)
    project = moved
    call("build", *args, examples=False)
    assert new.read_bytes() != original[1]
    second = call("build", *args, checked=False, examples=False)
    assert second.returncode and "new output path" in second.stderr
    again = tmp_path / "again.hive"
    call("build", "--target", "hive", "--native-baseline", new, "-o", again, examples=False)
    assert [output.read_bytes() for _, output in outputs] == original
    shutil.rmtree(project)
    commands = [[*CLI, "run", outputs[0][1]], [outputs[1][1]], [new], [*CLI, "run", again]]
    for cmd in commands:
        assert subprocess.check_output(cmd, cwd=tmp_path, env=env, text=True, timeout=120) == "main entry\n1\n25.0\n"


def test_native_cli_does_not_import_hosted_compiler():
    script = """
import sys
from b_lang import cli
cli.native.provider_command = lambda *a, **kw: 0
assert cli.main(["check", "app.bee", "--native-provider", "sample=provider.json"]) == 0
assert "b_lang.compiler" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", script], cwd=ROOT, check=True, timeout=30)


@pytest.mark.skipif(platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64"),
                    reason="direct signed C ABI requires supported Linux")
def test_native_provider_keeps_signed_64_bit_values_exact(tmp_path):
    if not shutil.which("go") or not shutil.which("cc"):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("needs Go and a C compiler")
        pytest.skip("needs Go and a C compiler")
    project = tmp_path / "source"
    project.mkdir()
    (project / "LICENSE").write_text("Local test fixture.\n")
    (project / "values.c").write_text("""
        #include <stdint.h>
        int64_t floor_value(void) { return INT64_MIN; }
        int64_t echo_value(int64_t x) { return x; }
        int64_t max_value(int64_t x, int64_t y) { return x > y ? x : y; }
    """)
    subprocess.run(["cc", "-shared", "-fPIC", "-o", "values.so", "values.c"],
                   cwd=project, check=True, timeout=30)
    (project / "provider.json").write_text(json.dumps({
        "library": "values.so", "license": "LICENSE",
        "functions": [{"name": name, "symbol": symbol, "arity": arity, "type": "i64"}
                      for name, symbol, arity in (
                          ("floor", "floor_value", 0), ("echo", "echo_value", 1),
                          ("maximum", "max_value", 2),
                      )],
    }))
    source = project / "app.bee"
    flags = ["--native-provider", "wide=provider.json"]
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    source.write_text("print wide.echo(1.5)\n")
    wrong = subprocess.run([*CLI, "check", source, *flags], cwd=project, env=env,
                           capture_output=True, timeout=60)
    assert wrong.returncode and b"E_TYPE" in wrong.stderr, wrong
    source.write_text("let x: Int = read_json(read_input())\nprint wide.maximum(x, -9007199254740993)\n"
                      "print wide.echo(x)\nprint wide.floor()\n")
    examples = project / "example.bee"
    examples.write_text("example wide.echo(-9007199254740993) == -9007199254740993\n")
    flags += ["--native-examples", str(examples)]
    outputs = [(["--self-contained"], tmp_path / "app"), ([], tmp_path / "app.hive")]
    for extra, out in outputs:
        subprocess.run([*CLI, "build", source, "--target", "hive", *flags, *extra, "-o", out],
                       cwd=project, env=env, check=True, timeout=90)
    shutil.rmtree(project)
    from b_lang import native
    vm = Path(native.engine()).resolve()
    isolated = {"PATH": "", "BPACK_CACHE": str(tmp_path / "run-cache")}
    for cmd in ([outputs[0][1]], [vm, "run", outputs[1][1]]):
        for value in (-(2**63), 2**63 - 1):
            result = subprocess.run(cmd, input=str(value), cwd=tmp_path, env=isolated,
                                    capture_output=True, text=True, timeout=60)
            expected = f"{max(value, -9007199254740993)}\n{value}\n{-2**63}\n"
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        for value in (-(2**63)-1, 2**63):
            wrong = subprocess.run(cmd, input=str(value), cwd=tmp_path, env=isolated,
                                   capture_output=True, text=True, timeout=60)
            assert wrong.returncode == 1 and not wrong.stdout, wrong
            assert "argument does not fit i64" in wrong.stderr, wrong


@pytest.mark.skipif(platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64"),
                    reason="native provider requires glibc Linux")
def test_native_preview_runs_typed_input_with_real_library_and_pins_baseline_edition(tmp_path):
    architecture = platform.machine()
    library = Path(f"/lib/{architecture}-linux-gnu/libm.so.6")
    license_file = Path("/usr/share/doc/libc6/copyright")
    if not library.is_file() or not license_file.is_file():
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("fixture requires glibc libm and its license")
        pytest.skip("missing glibc libm or its license")
    supplied = os.environ.get("BEE_TEST_PREBUILT_NATIVE_ENGINE")
    if not supplied and not (shutil.which("go") and shutil.which("cc")):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("fixture requires prebuilt Bee or the native build tools")
        pytest.skip("missing native toolchain")

    project = tmp_path / "source"
    project.mkdir()
    shutil.copyfile(library, project / "libm.so.6")
    shutil.copyfile(license_file, project / "LICENSE")
    (project / "provider.json").write_text(json.dumps({
        "library": "libm.so.6", "license": "LICENSE",
        "functions": [{"name": "hypot", "symbol": "hypot", "type": "f64", "arity": 2}],
    }))
    (project / "expected.bee").write_text("example maths.hypot(3.0, 4.0) == 5.0\n")
    (project / "app.bee").write_text(
        'record Invoice { number: Int }\n'
        'let rows: Dict[Text, Text] = read_json(read_input())\n'
        'let parsed: Dict[Text, Invoice] = {key: read_json(data) for key, data in rows where key != "skip"}\n'
        'print write_typed_json(parsed)\n'
        'print maths.hypot(3.0, 4.0)\n'
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    engine = Path(supplied).resolve() if supplied else None
    if engine:
        env.pop("BVM", None)
        env["PATH"] = str(engine.parent)

    def cli(action, *args):
        return subprocess.run(
            [*CLI, action, "app.bee", "--native-provider", "maths=provider.json", *args],
            cwd=project, env=env, text=True, capture_output=True, timeout=120,
        )

    frozen = cli("check", "--edition", "0.38")
    assert frozen.returncode and "needs one input and a target type" in frozen.stderr, frozen
    preview = cli("check", "--edition", "0.39-preview")
    assert preview.returncode == 0, preview
    (project / "b.toml").write_text('[language]\nedition = "0.39-preview"\n')

    hive, standalone = tmp_path / "app.hive", tmp_path / "app"
    base = ["--target", "hive", "--native-examples", "expected.bee"]
    for output, extra in ((hive, []), (standalone, ["--self-contained"])):
        sealed = cli("build", *base, *extra, "-o", output)
        assert sealed.returncode == 0, sealed
        with ZipFile(output) as archive:
            assert json.loads(archive.read("bpack.json"))["edition"] == "0.39-preview"

    conflict = cli("check", "--edition", "0.38.0")
    assert conflict.returncode and "project pins 0.39-preview" in conflict.stderr, conflict
    if not engine:
        from b_lang import native
        engine = Path(native.engine()).resolve()

    recovered = tmp_path / "snapshot.hive"
    subprocess.run([engine, "recover", standalone, "-o", recovered, "--native-snapshot", "--compress"],
                   cwd=tmp_path, env=env, check=True, timeout=60)
    original_hash = hashlib.sha256(recovered.read_bytes()).hexdigest()
    inspected = subprocess.run([engine, "inspect-native-contract", "--expect-sha256", original_hash, recovered],
                               cwd=tmp_path, env=env, capture_output=True, check=True, timeout=30)
    contract = json.loads(inspected.stdout)
    assert contract["edition"] == "0.39-preview"
    assert contract["examples"] == "example maths.hypot(3.0, 4.0) == 5.0\n"
    new_output = tmp_path / "replacement.hive"
    replacement = ["--target", "hive", "--native-baseline", recovered,
                   "--native-baseline-sha256", original_hash, "-o", new_output]
    (project / "b.toml").unlink()
    mismatched = cli("build", *replacement, "--edition", "0.38")
    assert mismatched.returncode and "accepted edition 0.39-preview" in mismatched.stderr, mismatched
    assert not new_output.exists()
    accepted = cli("build", *replacement, "--edition", "0.39-preview")
    assert accepted.returncode == 0, accepted
    assert hashlib.sha256(recovered.read_bytes()).hexdigest() == original_hash
    shutil.rmtree(project)

    for command in ([standalone], [engine, "run", hive], [engine, "run", recovered],
                    [engine, "run", new_output]):
        options = dict(cwd=tmp_path, env={"PATH": "", "BPACK_CACHE": str(tmp_path / "run-cache")},
                       capture_output=True, text=True, timeout=30)
        valid = subprocess.run(command, input=json.dumps({
            "a": '{"number":9007199254740993}', "skip": "not JSON",
        }), **options)
        assert (valid.returncode, valid.stderr) == (0, ""), valid
        assert list(map(json.loads, valid.stdout.splitlines())) == [{"a": {"number": 9007199254740993}}, 5.0]
        bad = subprocess.run(command, input=json.dumps({"a": '{"number":"8"}', "b": "not JSON"}), **options)
        assert bad.returncode and not bad.stdout and "expected int" in bad.stderr.lower(), bad


@pytest.mark.parametrize("seeded", [False, True], ids=["size", "seed_last"])
def test_native_read_only_buffer_is_checked(tmp_path, seeded):
    if (platform.system(), platform.machine()) not in {("Linux", "x86_64"), ("Linux", "aarch64")}:
        pytest.skip("direct native fixture targets Linux x86-64 or ARM64")
    if not shutil.which("cc") or not shutil.which("go"):
        pytest.skip("native fixture needs C and Go to build")
    lib = tmp_path / "libsizefixture.so"
    c = tmp_path / "fixture.c"
    c.write_text("""
#include <stddef.h>
#include <stdint.h>

RETURN_TYPE inspect_bytes(const void *payload, size_t countSEED_PARAM) {
    if (!payload) return 1;
    const unsigned char *bytes = payload;
    RETURN_TYPE result = INITIAL;
    for (size_t i = 0; i < count; ++i) result += bytes[i];
    return result;
}
""".replace("RETURN_TYPE", "uint64_t" if seeded else "size_t")
                .replace("SEED_PARAM", ", uint64_t seed" if seeded else "")
                .replace("INITIAL", "seed" if seeded else "(size_t)1 << 63"))
    subprocess.run(["cc", "-shared", "-fPIC", "-Wl,-soname," + lib.name, "-o", lib, c],
                   check=True, timeout=30)
    (tmp_path / "LICENSE.txt").write_text("Test fixture")
    spec = tmp_path / "provider.json"
    manifest = {
        "library": lib.name, "license": "LICENSE.txt",
        "functions": [{"name": "count", "symbol": "inspect_bytes", "type": "u64_seed_last_bytes" if seeded else "size_bytes",
                       "arity": 2 if seeded else 1}],
    }
    spec.write_text(json.dumps(manifest))
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache"),
           "BPACK_CACHE": str(tmp_path / "run-cache")}
    flags = ["--edition", "0.39-preview", "--native-provider", "fixture=provider.json"]
    seed = "9223372036854775808, " if seeded else ""
    source = tmp_path / "app.bee"
    source.write_text(f"print fixture.count({seed}[256])\n")
    check = subprocess.run([*CLI, "check", source, *flags], cwd=tmp_path, env=env,
                           capture_output=True, timeout=120)
    assert check.returncode and f"argument {2 if seeded else 1}: byte at index 0".encode() in check.stderr, check
    if seeded:
        source.write_text("print fixture.count(18446744073709551616, [])\n")
        check = subprocess.run([*CLI, "check", source, *flags], cwd=tmp_path, env=env,
                               capture_output=True, timeout=120)
        assert check.returncode and b"argument 1 does not fit u64" in check.stderr, check
    source.write_text(f"print fixture.count({seed}read_bytes())\nprint fixture.count({seed}[])\n")
    examples = tmp_path / "examples.bee"
    examples.write_text(f"example fixture.count({seed}[0, 128, 255]) == 9223372036854776191\n")
    archive = tmp_path / "direct"
    built = subprocess.run([*CLI, "build", source, *flags, "--native-examples", examples,
                            "--self-contained", "--target", "hive", "-o", archive],
                           cwd=tmp_path, env=env, capture_output=True, timeout=120)
    assert built.returncode == 0, built
    invalid = tmp_path / "range.bee"
    invalid.write_text(f"let bytes: List[Int] = read_json(read_input())\nprint fixture.count({seed}bytes)\n")
    rejected = tmp_path / "range"
    built = subprocess.run([*CLI, "build", invalid, *flags, "--self-contained", "--target", "hive", "-o", rejected],
                           cwd=tmp_path, env=env, capture_output=True, timeout=120)
    assert built.returncode == 0, built
    for path in (source, spec, c, lib, examples, invalid):
        path.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "new-cache")}
    for body, expected in ((b"\x00\x80\xff", b"9223372036854776191\n9223372036854775808\n"),
                           (b"", b"9223372036854775808\n9223372036854775808\n")):
        result = subprocess.run([archive], input=body, env=receiver, capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
    bad = subprocess.run([rejected], input=b"[0,-1]", env=receiver, capture_output=True, timeout=30)
    assert bad.returncode and not bad.stdout and b"byte at index 1" in bad.stderr, bad


def test_native_provider_assets_are_exact_in_portable_and_self_contained_hive(tmp_path):
    if (platform.system(), platform.machine()) not in {("Linux", "x86_64"), ("Linux", "aarch64")}:
        pytest.skip("native ABI assets require Linux x86-64 or ARM64")
    if not shutil.which("cc") or not shutil.which("go"):
        pytest.skip("native ABI fixture needs Go and a C compiler")
    project = tmp_path / "sender"
    project.mkdir()
    receiver = tmp_path / "receiver"
    receiver.mkdir()
    (project / "settings").mkdir()
    content = b"\x00\x80\xff\x07"
    asset = project / "settings/readings.bin"
    asset.write_bytes(content)
    c = project / "provider.c"
    c.write_text("""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
int64_t total(void) {
    const char *root = getenv("BPACK_ROOT");
    char path[4096];
    if (!root || snprintf(path, sizeof path, "%s/native-assets/r/settings/readings.bin", root) >= sizeof path)
        return -1;
    FILE *file = fopen(path, "rb");
    if (!file) return -2;
    int64_t sum = 0;
    for (int c; (c = fgetc(file)) != EOF;) sum += c;
    fclose(file);
    if (getenv("BEE_TEST_WRITE_REPLAY_FILE")) {
        if (snprintf(path, sizeof path, "%s/new-reading.bin", root) >= sizeof path) return -3;
        file = fopen(path, "wb");
        if (!file) return -4;
        fputs("new reading", file);
        fclose(file);
    }
    return sum;
}
""", encoding="utf-8")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", project / "provider.so", c], check=True, timeout=30)
    (project / "LICENSE.txt").write_text("test", encoding="utf-8")
    manifest = project / "provider.json"
    source = project / "app.bee"
    source.write_text("print r.total()\n", encoding="utf-8")
    expected_sha = hashlib.sha256(content).hexdigest()

    def write_manifest(assets):
        manifest.write_text(json.dumps({
            "library": "provider.so", "license": "LICENSE.txt", "assets": assets,
            "functions": [{"name": "total", "symbol": "total", "arity": 0, "type": "i64"}],
        }), encoding="utf-8")

    def call(*args, **env):
        return subprocess.run([*CLI, *args], cwd=project, capture_output=True, timeout=120,
                              env={**os.environ, "PYTHONPATH": str(ROOT), **env})

    options = ("--native-provider", "r=provider.json", "--edition", "0.39-preview")
    pair = {"path": "settings/readings.bin", "sha256": expected_sha}
    for declared, error in [
        ([{**pair, "sha256": "0" * 64}], b"SHA-256 mismatch"),
        ([{**pair, "path": "settings/missing.bin"}], b"no such file"),
        ([pair, pair], b"duplicate provider asset"),
    ]:
        write_manifest(declared)
        output = receiver / "blocked.hive"
        result = call("build", source, *options, "--target", "hive", "-o", output)
        assert result.returncode and error in result.stderr and not output.exists(), result
    write_manifest([pair])
    checked = call("check", source, *options)
    assert checked.returncode == 0, checked
    cases = project / "examples.bee"
    cases.write_text("example r.total() == 390\n", encoding="utf-8")
    ambient = tmp_path / "ambient"
    (ambient / "native-assets/r/settings").mkdir(parents=True)
    (ambient / "native-assets/r/settings/readings.bin").write_bytes(b"wrong ambient data")
    env = {"BPACK_ROOT": str(ambient)}
    result = call("check", source, *options, "--native-examples", cases, **env)
    assert result.returncode == 0, result
    result = call("check", source, *options, "--native-examples", cases,
                  "--native-example-jobs", "2", **env)
    assert result.returncode and b"require --native-example-jobs 1" in result.stderr, result
    baseline = receiver / "approved"
    result = call("build", source, *options, "--native-examples", cases,
                  "--target", "hive", "--self-contained", "-o", baseline, **env)
    assert result.returncode == 0, result
    baseline_bytes = baseline.read_bytes()
    receipt = hashlib.sha256(baseline_bytes).hexdigest()
    replacement = receiver / "replacement"
    replace = ("build", source, *options, "--native-baseline", baseline,
               "--native-baseline-sha256", receipt, "--target", "hive",
               "--self-contained", "-o", replacement)
    asset.write_bytes(b"\x00")
    write_manifest([{**pair, "sha256": hashlib.sha256(asset.read_bytes()).hexdigest()}])
    result = call(*replace, **env)
    assert result.returncode and b"E_LIBRARY_BEHAVIOR" in result.stderr, result
    assert not replacement.exists() and baseline.read_bytes() == baseline_bytes
    write_manifest([])
    (ambient / "native-assets/r/settings/readings.bin").write_bytes(content)
    result = call(*replace, **env)
    assert result.returncode and b"E_LIBRARY_BEHAVIOR" in result.stderr, result
    assert not replacement.exists() and baseline.read_bytes() == baseline_bytes
    asset.write_bytes(content[::-1])  # Same reading sum, different approved bytes.
    write_manifest([{**pair, "sha256": hashlib.sha256(asset.read_bytes()).hexdigest()}])
    result = call(*replace, **env, BEE_TEST_WRITE_REPLAY_FILE="1")
    assert result.returncode and b"changed staged native assets" in result.stderr, result
    assert not replacement.exists() and not (ambient / "new-reading.bin").exists()
    result = call(*replace, **env)
    assert result.returncode == 0 and replacement.read_bytes() != baseline_bytes, result
    for artifact, exact in [(baseline, content), (replacement, content[::-1])]:
        with ZipFile(artifact) as archive:
            digest = hashlib.sha256(exact).hexdigest()
            assert archive.read(f"blobs/{digest}") == exact
    asset.write_bytes(content)
    write_manifest([pair])
    outputs = {}
    manifests = {}
    for standalone in (False, True):
        for compact in (False, True):
            values = ["--self-contained"] if standalone else []
            if compact:
                values += ["--storage", "compact"]
            output = receiver / (f"data-{compact}" + ("" if standalone else ".hive"))
            result = call("build", source, *options, "--target", "hive", *values, "-o", output)
            assert result.returncode == 0, result
            outputs[standalone, compact] = output
            with ZipFile(output) as archive:
                index = json.loads(archive.read("bpack.json"))
                manifests[standalone, compact] = index
                record = next(f for f in index["targets"][0]["files"] if f["path"].startswith("native-assets/"))
                assert (record["path"], record["sha256"], record["size"], record.get("executable", False)) == (
                    "native-assets/r/settings/readings.bin", expected_sha, len(content), False,
                )
                assert archive.read(f"blobs/{expected_sha}") == content
                method = ZIP_DEFLATED if compact else ZIP_STORED
                assert all(archive.getinfo(name).compress_type == method for name in archive.namelist()
                           if name.startswith("blobs/"))
        assert manifests[standalone, True] == manifests[standalone, False]
    unsupported = call("build", source, *options, "--target", "hive", "--storage", "zstd",
                       "-o", receiver / "blocked.hive")
    assert unsupported.returncode and b"storage must be fast-start or compact" in unsupported.stderr
    assert not (receiver / "blocked.hive").exists()
    shutil.rmtree(project)
    from b_lang import native
    engine = native.engine(cabi=True)
    env = {"PATH": "", "HOME": str(receiver), "BPACK_ROOT": str(tmp_path / "not-the-bundle"),
           "BPACK_CACHE": str(receiver / "clean-cache")}
    target = "linux/amd64" if platform.machine() == "x86_64" else "linux/arm64"
    for artifact, exact in [(baseline, content), (replacement, content[::-1])]:
        recovered = receiver / (artifact.name + ".bin")
        result = subprocess.run(
            [engine, "export-hive-file", "--standalone", "--target", target,
             "--expect-sha256", hashlib.sha256(artifact.read_bytes()).hexdigest(),
             artifact, "native-assets/r/settings/readings.bin", "-o", recovered],
            cwd=receiver, env=env, capture_output=True, timeout=30,
        )
        assert result.returncode == 0 and recovered.read_bytes() == exact, result
        assert not Path(env["BPACK_CACHE"]).exists()
    outputs[True, "baseline"] = baseline
    outputs[True, "replacement"] = replacement
    for (standalone, _), output in outputs.items():
        args = [output] if standalone else [engine, "run", output]
        result = subprocess.run(args, cwd=receiver, env=env, capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, b"390\n", b""), result

def test_hive_stdio_gate_catches_drift_that_native_function_examples_miss(tmp_path):
    from b_lang import native

    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    machine = platform.machine()
    if platform.system() != "Linux" or machine not in ("x86_64", "aarch64"):
        pytest.skip("native ABI fixtures require Linux x86-64 or ARM64")
    if not shutil.which("go") or not shutil.which("cc"):
        pytest.skip("native test needs Go and a C compiler")
    libm = Path(f"/lib/{machine}-linux-gnu/libm.so.6")
    copyright_file = Path("/usr/share/doc/libc6/copyright")
    if not libm.is_file() or not copyright_file.is_file():
        pytest.skip("fixture needs glibc libm and its license")
    project = tmp_path / "source"
    project.mkdir()
    shutil.copyfile(libm, project / "libm.so.6")
    shutil.copyfile(copyright_file, project / "libm-license.txt")
    (project / "maths.json").write_text(json.dumps({
        "library": "libm.so.6", "license": "libm-license.txt",
        "functions": [{"name": "ldexp", "symbol": "ldexp", "type": "f64_f64_i32", "arity": 2}],
    }), encoding="utf-8")
    (project / "LICENSE").write_text("test-only implementation", encoding="utf-8")
    fixture = project / "offset.c"
    fixture.write_text(r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
int64_t adjustment(int64_t exp) {
    if (exp < 4) return 0;
    const char *root = getenv("BPACK_ROOT");
    char path[4096];
    if (!root || snprintf(path, sizeof(path), "%s/native-assets/offset/rate", root) >= sizeof(path))
        return 2;
    FILE *p = fopen(path, "rb");
    if (!p) return 2;
    int c = fgetc(p);
    fclose(p);
    return c == '1';
}
''', encoding="utf-8")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", "offset.so", fixture.name],
                   cwd=project, check=True, timeout=30)
    app = project / "app.bee"
    app.write_text("let exponent: Int = read_json(read_input())\n"
                   "print maths.ldexp(1.25, exponent + offset.adjust(exponent))\n", encoding="utf-8")
    examples = project / "examples.bee"
    examples.write_text("example offset.adjust(3) == 0\nexample maths.ldexp(1.25, 3) == 10.0\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "BPACK_CACHE": str(tmp_path / "build-cache")}

    def build(out, number, storage="fast-start", standalone=True):
        rate = project / "rate"
        rate.write_text(number, encoding="utf-8")
        (project / "offset.json").write_text(json.dumps({
            "library": "offset.so", "license": "LICENSE",
            "assets": [{"path": rate.name, "sha256": digest(rate)}],
            "functions": [{"name": "adjust", "symbol": "adjustment", "type": "i64", "arity": 1}],
        }), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-m", "b_lang.cli", "build", app, "--target", "hive",
             *(["--self-contained"] if standalone else []), "--edition", "0.39-preview", "--storage", storage,
             "--native-provider", "offset=offset.json", "--native-provider", "maths=maths.json",
             "--native-examples", examples, "-o", out],
            cwd=project, env=env, capture_output=True, timeout=120,
        )
        assert result.returncode == 0, result

    old, equivalent, drift = (tmp_path / name for name in ("approved", "equivalent", "drift"))
    build(old, "0")
    build(equivalent, "0", "compact")
    build(drift, "1")
    portable = tmp_path / "candidate.hive"
    build(portable, "0", standalone=False)
    cases = tmp_path / "approved.json"
    cases.write_text(json.dumps([{"stdin": "3", "stdout": "10.0\n"},
                                 {"stdin": "4", "stdout": "20.0\n"}]), encoding="utf-8")
    originals = {p: digest(p) for p in (old, equivalent, drift, cases, portable)}
    assert originals[old] != originals[equivalent]
    engine = native.engine(cabi=True)
    shutil.rmtree(project)
    isolated = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "ambient-cache"),
                "BEE_HIVE_TIMING": "1"}

    def compare(candidate, receipt=None, cases_receipt=None, publish=None):
        return subprocess.run(
            [engine, "check-hive-stdio", f"{originals[old]}={old}",
             f"{receipt or originals[candidate]}={candidate}", f"{cases_receipt or originals[cases]}={cases}",
             *(["--publish", publish] if publish else [])],
            cwd=tmp_path, env=isolated, capture_output=True, timeout=35,
        )

    for candidate in (equivalent, portable):
        accepted = compare(candidate)
        assert (accepted.returncode, accepted.stdout, accepted.stderr) == (
            0, b"Whole-program cases matched both Hive receipts.\n", b"",
        ), accepted
    rejected = compare(drift)
    assert rejected.returncode and not rejected.stdout, rejected
    assert b"case 2: candidate stdout differs" in rejected.stderr and b"40.0" not in rejected.stderr, rejected
    rejected = compare(equivalent, receipt="0" * 64)
    assert rejected.returncode and not rejected.stdout and b"candidate: Hive SHA-256 mismatch" in rejected.stderr
    rejected = compare(equivalent, cases_receipt="0" * 64)
    assert rejected.returncode and not rejected.stdout and b"cases SHA-256 mismatch" in rejected.stderr
    release = tmp_path / "published"
    for candidate in (drift, portable):
        rejected = compare(candidate, publish=release)
        assert rejected.returncode == 1 and not rejected.stdout and not release.exists(), rejected
    accepted = compare(equivalent, publish=release)
    assert accepted.returncode == 0 and not accepted.stderr, accepted
    record = json.loads(accepted.stdout)
    assert record["standalone"] is True and record["hive_sha256"] == digest(release) == originals[equivalent]
    assert os.access(release, os.X_OK)
    proof = tmp_path / "receipt.json"
    proof.write_bytes(accepted.stdout)
    for args in [(release,), ("--baseline", old)]:
        verified = subprocess.run([engine, "verify", "--publication", digest(proof) + "=" + str(proof), *args],
                                  cwd=tmp_path, env=isolated, capture_output=True, timeout=30)
        assert verified.returncode == 0 and not verified.stderr, verified
    assert {p: digest(p) for p in originals} == originals
    assert not (tmp_path / "ambient-cache").exists()


def test_native_two_byte_spans_match_pinned_openssl(tmp_path):
    import ctypes
    import re

    machine = platform.machine()
    if platform.system() != "Linux" or machine not in ("x86_64", "aarch64"):
        pytest.skip("native ABI byte spans need Linux x86-64 or ARM64")
    if not shutil.which("go") or not shutil.which("cc") or not shutil.which("readelf"):
        pytest.skip("test needs Go and its C toolchain")
    libraries = Path(f"/lib/{machine}-linux-gnu")
    crypto = libraries / "libcrypto.so.3"
    docs = Path("/usr/share/doc")
    if not crypto.is_file() or not (docs / "openssl/copyright").is_file():
        pytest.skip("OpenSSL 3 runtime and its license are needed")
    project = tmp_path / "source"
    project.mkdir()
    depdir = project / "deps"
    depdir.mkdir()
    packages = {"libz.so.1": "zlib1g", "libzstd.so.1": "libzstd1"}
    system = {"libc.so.6", "libdl.so.2", "libpthread.so.0", "libm.so.6", "librt.so.1",
              "ld-linux-x86-64.so.2", "ld-linux-aarch64.so.1"}
    dependencies = {}
    pending = [crypto]
    while pending:
        lib = pending.pop()
        tags = subprocess.check_output(["readelf", "-d", lib], text=True, timeout=30)
        for dep in re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", tags):
            if dep in system or dep in dependencies:
                continue
            license_path = docs / packages.get(dep, "absent") / "copyright"
            if not (libraries / dep).is_file() or not license_path.is_file():
                pytest.skip(f"missing licensed OpenSSL dependency {dep}")
            pending.append(libraries / dep)
            dependencies[dep] = dep + ".license"
            shutil.copyfile(libraries / dep, depdir / dep)
            shutil.copyfile(license_path, depdir / dependencies[dep])
    shutil.copyfile(crypto, project / crypto.name)
    shutil.copyfile(docs / "openssl/copyright", project / "license")
    (project / "crypto.json").write_text(json.dumps({
        "library": crypto.name, "license": "license", "dependency_dir": "deps",
        "dependency_licenses": dependencies,
        "functions": [{"name": "compare", "symbol": "CRYPTO_memcmp", "type": "i32_two_bytes", "arity": 2}],
    }), encoding="utf-8")
    app = project / "app.bee"
    flags = ["--edition", "0.39-preview", "--native-provider", "crypto=crypto.json"]
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    for expr, diagnostic in (
        ('crypto.compare([0], "no")', b"E_TYPE"),
        ("crypto.compare([0], [1,2])", b"equal-length byte buffers"),
        ("crypto.compare([0], [256])", b"argument 2: byte at index 0"),
    ):
        app.write_text("print " + expr + "\n", encoding="utf-8")
        result = subprocess.run([*CLI, "check", app, *flags], cwd=project, env=env,
                                capture_output=True, timeout=90)
        assert result.returncode and diagnostic in result.stderr, result
    app.write_text("let buffers: List[List[Int]] = read_json(read_input())\n"
                   "let left: List[Int] = buffers[0] ?? []\n"
                   "let right: List[Int] = buffers[1] ?? []\n"
                   "print crypto.compare(left, right) == 0\n", encoding="utf-8")
    cases = project / "examples.bee"
    cases.write_text("example crypto.compare([], []) == 0\nexample crypto.compare([0,255], [0,255]) == 0\n",
                     encoding="utf-8")
    artifact = tmp_path / "byte-compare"
    result = subprocess.run([*CLI, "build", app, *flags, "--target", "hive", "--self-contained",
                             "--native-examples", cases, "-o", artifact], cwd=project, env=env,
                            capture_output=True, timeout=90)
    assert result.returncode == 0, result
    encoded = hashlib.sha256(crypto.read_bytes()).hexdigest()
    with ZipFile(artifact) as archive:
        assert archive.read(f"blobs/{encoded}") == crypto.read_bytes()
    compare = ctypes.CDLL(str(crypto)).CRYPTO_memcmp
    compare.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
    compare.restype = ctypes.c_int
    shutil.rmtree(project)
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "offline-cache")}
    all_bytes = bytes(range(256)) * 2
    pairs = ((b"", b""), (all_bytes, all_bytes), (all_bytes, all_bytes[:-1] + b"\x00"),
             (b"\x00\x80\xff", b"\x00\x81\xff"))
    for left, right in pairs:
        expected = b"True\n" if compare(left, right, len(left)) == 0 else b"False\n"
        data = json.dumps([list(left), list(right)]).encode()
        received = subprocess.run([artifact], input=data, env=receiver, capture_output=True, timeout=30)
        assert (received.returncode, received.stdout, received.stderr) == (0, expected, b""), received
    for data, diagnostic in ((b"[[1],[1,2]]", b"must have equal lengths"),
                             (b"[[0],[-1]]", b"byte at index 0")):
        result = subprocess.run([artifact], input=data, env=receiver, capture_output=True, timeout=30)
        assert result.returncode and not result.stdout and diagnostic in result.stderr, result
