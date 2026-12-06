"""Seal real native buffer functions through the Bee CLI."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import zlib

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_zlib_text_examples_survive_offline_library_replacement(tmp_path):
    arch = platform.machine()
    if platform.system() != "Linux" or arch not in ("x86_64", "aarch64"):
        pytest.skip("native Hive needs supported Linux")
    library = Path(f"/lib/{arch}-linux-gnu/libz.so.1")
    license_file = Path("/usr/share/doc/zlib1g/copyright")
    if not (library.is_file() and license_file.is_file() and shutil.which("cc") and shutil.which("go")):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("fixture needs zlib, its license, Go, and a C compiler")
        pytest.skip("missing native toolchain or zlib")
    project = tmp_path / "source"
    project.mkdir()
    shutil.copyfile(library, project / "libchecksum.so")
    shutil.copyfile(license_file, project / "LICENSE")
    (project / "provider.json").write_text(json.dumps({
        "library": "libchecksum.so", "license": "LICENSE",
        "functions": [{"name": "checksum", "symbol": "crc32_z", "type": "u64_text", "arity": 2}],
    }), encoding="utf-8")
    inputs = ["Bee 🍯", "", 'Be\0"e']
    calls = [f"compression.checksum(33, {json.dumps(value, ensure_ascii=False)})" for value in inputs]
    expected = [zlib.crc32(value.encode("utf-8"), 33) for value in inputs]
    (project / "app.bee").write_text("".join(f"print {call}\n" for call in calls), encoding="utf-8")
    (project / "examples.bee").write_text(
        "".join(f"example {call} == {answer}\n" for call, answer in zip(calls, expected)), encoding="utf-8"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    env.pop("BVM", None)

    def cli(action, *args):
        return subprocess.run(
            [sys.executable, "-m", "b_lang.cli", action, "app.bee", "--native-provider",
             "compression=provider.json", *args],
            cwd=project, env=env, text=True, capture_output=True, timeout=120,
        )

    # Only literal inputs are allowed, even when an expression would produce Text.
    (project / "invalid.bee").write_text(
        'example compression.checksum(33, "Bee" + " 🍯") == 0\n', encoding="utf-8"
    )
    assert cli("check", "--native-examples", "invalid.bee").returncode == 1
    old, new = tmp_path / "previous", tmp_path / "replacement"
    flags = ("--target", "hive", "--self-contained")
    sealed = cli("build", *flags, "--native-examples", "examples.bee", "-o", str(old))
    assert sealed.returncode == 0, sealed.stderr
    old_bytes = old.read_bytes()

    # Supply the same ABI with observably wrong behavior. Only the archived
    # examples should decide whether the new library is accepted.
    (project / "examples.bee").unlink()
    (project / "bad.c").write_text(
        "#include <stddef.h>\nunsigned long crc32_z(unsigned long seed, "
        "const unsigned char *data, size_t size) { return 0; }\n",
        encoding="utf-8",
    )
    subprocess.run(["cc", "-shared", "-fPIC", "-o", "libchecksum.so", "bad.c"],
                   cwd=project, check=True, timeout=30)
    rejected = cli("build", *flags, "--native-baseline", str(old), "-o", str(new))
    assert rejected.returncode == 1 and "E_LIBRARY_BEHAVIOR" in rejected.stderr, rejected.stderr
    assert not new.exists() and old.read_bytes() == old_bytes

    shutil.rmtree(project)
    restored = subprocess.run(
        [old], cwd=tmp_path, env={"PATH": "", "BPACK_CACHE": str(tmp_path / "run-cache")},
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert restored.stdout.splitlines() == list(map(str, expected))


def test_zlib_bytes_are_exact_and_guarded_before_the_native_call(tmp_path):
    arch = platform.machine()
    if platform.system() != "Linux" or arch not in ("x86_64", "aarch64"):
        pytest.skip("native Hive needs supported Linux")
    library = Path(f"/lib/{arch}-linux-gnu/libz.so.1")
    license_file = Path("/usr/share/doc/zlib1g/copyright")
    if not (library.is_file() and license_file.is_file() and shutil.which("cc") and shutil.which("go")):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("fixture needs zlib, its license, Go, and a C compiler")
        pytest.skip("missing native toolchain or zlib")
    project = tmp_path / "source"
    project.mkdir()
    shutil.copyfile(library, project / "zlib.so")
    shutil.copyfile(license_file, project / "LICENSE")
    (project / "provider.json").write_text(json.dumps({
        "library": "zlib.so", "license": "LICENSE",
        "functions": [
            {"name": "crc", "symbol": "crc32_z", "type": "u64_bytes", "arity": 2},
            {"name": "adler", "symbol": "adler32_z", "type": "u64_bytes", "arity": 2},
        ],
    }), encoding="utf-8")
    program = project / "report.bee"
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    env.pop("BVM", None)

    def cli(action, *args):
        return subprocess.run(
            [sys.executable, "-m", "b_lang.cli", action, program, "--native-provider", "z=provider.json", *args],
            cwd=project, env=env, text=True, capture_output=True, timeout=120,
        )

    for source, diagnostic in (
        ('print z.crc(0, "not a byte list")', "E_TYPE"),
        ("print z.crc(0, [0, 256])", "byte at index 1 must be an Int from 0 to 255"),
        ("print z.crc(-1, [0])", "does not fit u64"),
    ):
        program.write_text(source + "\n", encoding="utf-8")
        invalid = cli("check")
        assert invalid.returncode and diagnostic in invalid.stderr, invalid

    program.write_text(
        "let data: List[Int] = read_json(read_input())\n"
        "print z.crc(33, data)\nprint z.adler(1, data)\n",
        encoding="utf-8",
    )
    checked = cli("check")
    assert not checked.returncode, checked.stderr
    standalone, hive = tmp_path / "report", tmp_path / "report.hive"
    for extra, output in [(["--self-contained"], standalone), ([], hive)]:
        result = cli("build", "--target", "hive", *extra, "-o", output)
        assert not result.returncode, result.stderr
    shutil.rmtree(project)
    from b_lang import native
    for cmd in ([standalone], [native.engine(), "run", hive]):
        run_env = {"PATH": "", "BPACK_CACHE": str(tmp_path / "empty-path-cache")}
        for data in ([], [0, 1, 128, 255], list(range(256))):
            sample = bytes(data)
            expected = f"{zlib.crc32(sample, 33)}\n{zlib.adler32(sample, 1)}\n"
            replay = subprocess.run(cmd, input=json.dumps(data), cwd=tmp_path, env=run_env,
                                    text=True, capture_output=True, timeout=30)
            assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay
        for data in ([0, -1], [0, 256], [0, 9007199254740993]):
            rejected = subprocess.run(cmd, input=json.dumps(data), cwd=tmp_path, env=run_env,
                                      text=True, capture_output=True, timeout=30)
            assert rejected.returncode and not rejected.stdout
            assert "byte at index 1 must be an Int from 0 to 255" in rejected.stderr, rejected.stderr


def test_hive_keeps_binary_release_examples_for_later_provider_updates(tmp_path):
    import base64
    import hashlib
    from zipfile import ZipFile

    arch = platform.machine()
    if platform.system() != "Linux" or arch not in ("x86_64", "aarch64"):
        pytest.skip("native Hive needs supported Linux")
    library = Path(f"/lib/{arch}-linux-gnu/libz.so.1")
    license_file = Path("/usr/share/doc/zlib1g/copyright")
    if not (library.is_file() and license_file.is_file() and shutil.which("cc") and shutil.which("go")):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("fixture needs zlib, its license, Go, and a C compiler")
        pytest.skip("missing native toolchain or zlib")
    project = tmp_path / "source"
    project.mkdir()
    shutil.copyfile(library, project / "libz.so.1")
    shutil.copyfile(license_file, project / "LICENSE")
    (project / "provider.json").write_text(json.dumps({
        "library": "provider.so", "license": "LICENSE",
        "dependencies": [{"library": "libz.so.1", "license": "LICENSE"}],
        "functions": [{"name": "checksum", "symbol": "bee_checksum", "type": "u64_bytes", "arity": 2}],
    }), encoding="utf-8")
    (project / "adapter.c").write_text(
        "#include <stddef.h>\n"
        "extern unsigned long crc32_z(unsigned long, const unsigned char *, size_t);\n"
        "int bee_fixture_revision(void) { return REVISION; }\n"
        "unsigned long bee_checksum(unsigned long seed, const unsigned char *data, size_t size) {\n"
        "    return crc32_z(seed, data, size) + DELTA;\n"
        "}\n",
        encoding="utf-8",
    )
    app = project / "app.bee"
    app.write_text("let packet: List[Int] = [0, 128, 255]\nprint z.checksum(33, packet)\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    env.pop("BVM", None)

    def cli(action, *args):
        return subprocess.run(
            [sys.executable, "-m", "b_lang.cli", action, app, "--native-provider", "z=provider.json", *args],
            cwd=project, env=env, text=True, capture_output=True, timeout=120,
        )

    def build_library(revision, delta):
        subprocess.run(["cc", "-shared", "-fPIC", f"-DREVISION={revision}", f"-DDELTA={delta}",
                        "-o", "provider.so", "adapter.c", "-L.", "-l:libz.so.1"],
                       cwd=project, check=True, timeout=30)
        return hashlib.sha256((project / "provider.so").read_bytes()).hexdigest()

    examples = project / "examples.bee"
    build1 = build_library(1, 0)
    for expression, message in (
        ("[0, 256]", "expected an integer from 0 to 255"),
        ("[-1]", "expected an integer from 0 to 255"),
        ("[1 + 1]", 'expected ","'),
        ('read_json("[]")', 'expected "["'),
    ):
        examples.write_text(f"example z.checksum(33, {expression}) == 33\n", encoding="utf-8")
        result = cli("check", "--native-examples", examples)
        assert result.returncode == 1 and message in result.stderr, result

    expected = zlib.crc32(bytes([0, 128, 255]), 33)
    evidence = f"example z.checksum(33, []) == 33\nexample z.checksum(33, [0,128,255]) == {expected}\n".encode()
    examples.write_bytes(evidence)
    old, accepted, rejected = [tmp_path / name for name in ("old-app", "accepted-app", "rejected-app")]
    flags = ["--target", "hive", "--self-contained"]
    first = cli("build", *flags, "--native-examples", examples, "-o", old)
    assert first.returncode == 0, first.stderr
    old_hash = hashlib.sha256(old.read_bytes()).hexdigest()
    from b_lang import native
    vm = native.engine()
    snapshot = tmp_path / "baseline.hive"
    subprocess.run([vm, "recover", old, "-o", snapshot, "--native-snapshot", "--expect-sha256", old_hash],
                   cwd=tmp_path, env=env, check=True, timeout=60)
    receipt = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    examples.unlink()
    replacement = ["--native-baseline", snapshot, "--native-baseline-sha256", receipt]
    build2 = build_library(2, 0)
    assert build1 != build2
    result = cli("build", *flags, *replacement, "-o", accepted)
    assert result.returncode == 0, result.stderr
    approved_hash = hashlib.sha256(accepted.read_bytes()).hexdigest()
    build3 = build_library(3, 1)
    assert build3 not in (build1, build2)
    result = cli("build", *flags, *replacement, "-o", rejected)
    assert result.returncode == 1 and "E_LIBRARY_BEHAVIOR" in result.stderr
    assert "z.checksum(33, []) == 33" in result.stderr, result.stderr
    assert not rejected.exists()
    assert hashlib.sha256(old.read_bytes()).hexdigest() == old_hash
    assert hashlib.sha256(accepted.read_bytes()).hexdigest() == approved_hash
    assert hashlib.sha256(snapshot.read_bytes()).hexdigest() == receipt
    shutil.rmtree(project)
    for binary in (old, accepted):
        with ZipFile(binary) as archive:
            manifest = json.loads(archive.read("bpack.json"))
            contract = next(item for item in manifest["targets"][0]["files"] if item["path"] == "native-contract/v1.json")
            raw = json.loads(archive.read("blobs/" + contract["sha256"]))
            assert base64.b64decode(raw["examples"]) == evidence
        answer = subprocess.run([binary], cwd=tmp_path, env={"PATH": "", "BPACK_CACHE": str(tmp_path / "offline")},
                                capture_output=True, text=True, timeout=60)
        assert (answer.returncode, answer.stdout, answer.stderr) == (0, f"{expected}\n", ""), answer


def test_inline_binary_input_replays_with_ordered_seed_and_no_remaining_bytes(tmp_path):
    arch = platform.machine()
    if platform.system() != "Linux" or arch not in ("x86_64", "aarch64"):
        pytest.skip("native Hive needs supported Linux")
    library = Path(f"/lib/{arch}-linux-gnu/libz.so.1")
    license_file = Path("/usr/share/doc/zlib1g/copyright")
    if not (library.is_file() and license_file.is_file() and shutil.which("cc") and shutil.which("go")):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("fixture needs zlib, its license, Go, and a C compiler")
        pytest.skip("missing native toolchain or zlib")
    source = tmp_path / "source"
    source.mkdir()
    shutil.copyfile(library, source / "libchecksum.so")
    shutil.copyfile(license_file, source / "LICENSE")
    (source / "provider.json").write_text(json.dumps({
        "library": "libchecksum.so", "license": "LICENSE",
        "functions": [{"name": "checksum", "symbol": "crc32_z", "type": "u64_bytes", "arity": 2}],
    }), encoding="utf-8")
    app = source / "app.bee"
    app.write_text(
        "fn read_seed() -> Int = read_json(next_line())\n"
        "print z.checksum(read_seed(), read_bytes())\n"
        "print tally(read_bytes())\n",
        encoding="utf-8",
    )
    executable = tmp_path / "verified"
    built = subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", app, "--edition", "0.39-preview",
         "--target", "hive", "--self-contained", "--native-provider", "z=provider.json", "-o", executable],
        cwd=source, env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True, timeout=120,
    )
    assert built.returncode == 0, built.stderr
    shutil.rmtree(source)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "offline")}
    for payload in (b"", bytes(range(256)) * 2, bytes(range(256)) * 4097):
        result = subprocess.run([executable], input=b"13\r\n"+payload, cwd=tmp_path, env=env,
                                capture_output=True, timeout=60)
        assert (result.returncode, result.stdout, result.stderr) == (
            0, f"{zlib.crc32(payload, 13)}\n0\n".encode(), b"",
        ), result
    bad_seed = subprocess.run([executable], input=b"-1\r\n\xff\x00", cwd=tmp_path, env=env,
                              capture_output=True, timeout=60)
    assert (bad_seed.returncode, bad_seed.stdout, bad_seed.stderr) == (
        1, b"", b"E_NATIVE_ABI: argument does not fit u64\n",
    ), bad_seed
