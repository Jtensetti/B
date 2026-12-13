"""Release probes for the ordinary CLI, including error cases after source deletion."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import zipfile

import pytest

from b_lang import native
from scripts.release_interop import replay

ROOT = Path(__file__).resolve().parents[1]
EDITION = "0.39-preview"
CLI = [sys.executable, "-m", "b_lang.cli"]
RELEASE = os.getenv("BEE_CLEAN_RECIPIENT") == "1"


def require(condition, reason):
    if not condition:
        if RELEASE:
            pytest.fail(reason)
        pytest.skip(reason)


def invoke(source, command, *args, data=b"", native_engine=None):
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    if native_engine:
        env["BVM"] = native_engine
    return subprocess.run([*CLI, command, source, "--edition", EDITION, *args], input=data,
                          cwd=source.parent, env=env, capture_output=True, timeout=240)


def digest(hive):
    with hive.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def test_resolve_release_from_encoded_catalog(tmp_path):
    require(sys.platform in ("linux", "darwin") and shutil.which("go") and shutil.which("node")
            and importlib.util.find_spec("PyInstaller"), "Linux or macOS, Go, Node and the bpack extra required")
    fixture = ROOT / "experiments/node-interop"
    require((fixture / "node_modules/semver").is_dir(), "npm ci --prefix experiments/node-interop")
    project = tmp_path / "source"
    shutil.copytree(fixture / "node_modules", project / "node_modules")
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(fixture / name, project / name)
    source = project / "resolve.bee"
    program = (fixture / source.name).read_text(encoding="utf-8")
    for call, bad in [
        ("url.QueryUnescape(read_input())", "url.QueryUnescape(42)"),
        ("data.loads(raw)", "data.loads(42)"),
        ("releases.maxSatisfying(catalog", 'releases.maxSatisfying("2.2.0"'),
    ]:
        source.write_text(program.replace(call, bad), encoding="utf-8")
        rejected = invoke(source, "check", "--strict")
        assert rejected.returncode and b"E_TYPE" in rejected.stderr, rejected
    source.write_text(program, encoding="utf-8")
    checked = invoke(source, "check", "--strict")
    assert checked.returncode == 0, checked
    rows = [
        {"stdin": "%5B%222.3.4%22%2C%223.4.5%22%2C%222.1.1%22%5D\n", "stdout": "2.3.4\n"},
        {"stdin": "%ZZ\n", "stdout": "bad query\n"},
        # Replacing 0xff with U+FFFD would wrongly blame the version parser.
        {"stdin": '%5B%22%FF%22%2C%222.3.4%22%5D\n', "stdout": "bad query\n"},
        {"stdin": "%5B\n", "stdout": "bad JSON\n"},
        {"stdin": '["2.3.4","not-a-version"]\n', "stdout": "bad version\n"},
        {"stdin": '["2.5.0-rc.2","3.0.0"]\n', "stdout": "no compatible version\n"},
    ]
    for row in rows:
        live = invoke(source, "run", "--strict", data=row["stdin"].encode())
        assert (live.returncode, live.stdout, live.stderr) == (0, row["stdout"].encode(), b""), live
    cases = project / "cases.json"
    cases.write_text(json.dumps(rows, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    hive = tmp_path / "resolve.hive"
    built = invoke(source, "build", "--strict", "--target", "hive", "-o", hive,
                   "--workflow-cases", cases, "--print-workflow-receipt")
    assert built.returncode == 0, built
    receipt = json.loads(built.stdout)
    assert receipt == dict(format="bee-hive-workflow-v1", case_count=len(rows),
                           cases_sha256=digest(cases), hive_sha256=digest(hive))
    with zipfile.ZipFile(hive) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        files = {f["path"]: f["sha256"] for f in manifest["targets"][0]["files"]}
        assert manifest["edition"] == EDITION
        assert any(p.startswith("hosts/go-") for p in files)
        if sys.platform == "darwin":
            assert ("python/_internal/Python" in files or
                    any(p.startswith("python/_internal/libpython") and p.endswith(".dylib") for p in files))
        else:
            assert any(p.startswith("python/_internal/libpython") for p in files)
        assert files["node/bin/node"] == digest(Path(shutil.which("node")))
        path = "node_modules/semver/package.json"
        assert files[f"node/app/{path}"] == digest(project / path)
        assert json.loads((project / path).read_text(encoding="utf-8"))["version"] == "7.8.5"
    bvm = Path(native.engine()).resolve()
    shutil.rmtree(project)
    for row in rows:
        result = replay(bvm, hive, receipt["hive_sha256"], row["stdin"].encode(), managed=True)
        assert (result.returncode, result.stdout, result.stderr) == (0, row["stdout"].encode(), b""), result
    bad = replay(bvm, hive, receipt["hive_sha256"], b'[2]\n', managed=True)
    assert bad.returncode and not bad.stdout and b"Expected Text at boundary" in bad.stderr, bad
    denied = replay(bvm, hive, "0" * 64, b"[]", managed=True)
    assert denied.returncode and not denied.stdout and b"SHA-256 mismatch" in denied.stderr, denied
    print("Go/Python/npm", hive.stat().st_size, receipt, "isolated", RELEASE)


def test_direct_zlib_cpp_and_zig(tmp_path):
    """Compare CRC32 across a transfer and check zero padding in one native Hive."""
    require(sys.platform == "linux" and platform.machine() in ("x86_64", "aarch64")
            and shutil.which("g++") and importlib.util.find_spec("ziglang"),
            "Linux glibc, g++ and ziglang==0.15.2 required")
    import ziglang

    compiler = shutil.which("bvm-native") or os.getenv("BEE_TEST_PREBUILT_NATIVE_ENGINE")
    require(compiler, "build bvm-native with -tags bee_native_cabi")
    project = tmp_path / "source"
    project.mkdir()
    zlib = Path(f"/lib/{platform.machine()}-linux-gnu/libz.so.1")
    shutil.copyfile(zlib, project / "zlib.so")
    (project / "count.cpp").write_text("""#include <algorithm>
#include <cstddef>
extern "C" std::size_t count_zero(const unsigned char *p, std::size_t len) {
    return std::count(p, p + len, 0);
}
""", encoding="utf-8")
    subprocess.run(["g++", "-shared", "-fPIC", "-O2", "-fno-exceptions", "-Wl,--as-needed",
                    "count.cpp", "-o", "count.so"], cwd=project, check=True, timeout=60)
    (project / "check.zig").write_text("""const std = @import("std");
export fn checksum(ptr: [*]const u8, len: usize) usize {
    return std.hash.Crc32.hash(ptr[0..len]);
}
""", encoding="utf-8")
    zig = Path(ziglang.__file__).parent
    subprocess.run([zig / "zig", "build-lib", "-dynamic", "-fPIC", "-O", "ReleaseSafe", "check.zig",
                    "-femit-bin=check.so"], cwd=project, check=True, timeout=180)
    licenses = [ROOT / "LICENSE", Path("/usr/share/doc/zlib1g/copyright"),
                Path("/usr/share/doc/libstdc++6/copyright"), zig / "LICENSE"]
    (project / "licenses.txt").write_bytes(b"\n".join(path.read_bytes() for path in licenses))
    providers = []
    files = ("zlib.so", "count.so", "check.so")
    for lib, (alias, symbol, kind, arity) in zip(files, [
        ("upstream", "crc32_z", "u64_bytes", 2),
        ("cpp", "count_zero", "size_bytes", 1),
        ("zig", "checksum", "size_bytes", 1),
    ], strict=True):
        manifest = {"library": lib, "license": "licenses.txt",
                    "functions": [{"name": symbol, "symbol": symbol, "type": kind, "arity": arity}]}
        (project / f"{alias}.json").write_text(json.dumps(manifest), encoding="utf-8")
        providers += ["--native-provider", f"{alias}={alias}.json"]
    source = project / "checksums.bee"
    for call in ("upstream.crc32_z(0, ", "cpp.count_zero(", "zig.checksum("):
        source.write_text(f'print {call}"bad")\n', encoding="utf-8")
        rejected = invoke(source, "check", *providers, native_engine=compiler)
        assert rejected.returncode and b"E_TYPE" in rejected.stderr, rejected
    source.write_text("""record Packet { sent: List[Int], received: List[Int], padding: List[Int] }
let packet: Packet = read_json(read_input())
let crc = upstream.crc32_z(0, packet.sent)
let received = zig.checksum(packet.received)
let zeros = cpp.count_zero(packet.padding)
print if crc != received then "bad checksum" else if zeros != tally(packet.padding) then "bad padding" else spell(crc)
""", encoding="utf-8")
    checked = invoke(source, "check", *providers, native_engine=compiler)
    assert checked.returncode == 0, checked
    hive = tmp_path / "checksums.hive"
    built = invoke(source, "build", "--target", "hive", "-o", hive, *providers, native_engine=compiler)
    assert built.returncode == 0, built
    with zipfile.ZipFile(hive) as archive:
        for lib in files:
            assert archive.read(f"blobs/{digest(project / lib)}") == (project / lib).read_bytes()
    receipt = digest(hive)
    bvm = Path(native.engine()).resolve()
    shutil.rmtree(project)
    def receive(sent, received, padding):
        data = json.dumps(dict(sent=sent, received=received, padding=padding)).encode()
        return replay(bvm, hive, receipt, data)

    for payload, expected in [
        ([], b"0\n"), (list(b"123456789"), b"3421780262\n"), ([0, 255, 0, 128], b"1919183057\n"),
    ]:
        result = receive(payload, payload, [0, 0])
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
    for received, padding, expected in [([1], [0], b"bad checksum\n"), ([0], [1], b"bad padding\n")]:
        result = receive([0], received, padding)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
    for index in range(3):
        inputs = [[0], [0], [0]]
        inputs[index] = [0, 256]
        bad = receive(*inputs)
        assert bad.returncode and not bad.stdout and b"byte at index 1" in bad.stderr, bad
    denied = replay(bvm, hive, "0" * 64, b"{}")
    assert denied.returncode and not denied.stdout and b"SHA-256 mismatch" in denied.stderr, denied
    print("C/C++/Zig", hive.stat().st_size, receipt, "isolated", RELEASE)


def test_integer_provider_preserves_calls_and_guards(tmp_path):
    """Calls are observable even when a loop supplies identical arguments."""
    require(sys.platform == "linux" and platform.machine() in ("x86_64", "aarch64")
            and shutil.which("cc"), "Linux C ABI required")
    compiler = os.getenv("BEE_TEST_PREBUILT_NATIVE_ENGINE") or shutil.which("bvm-native")
    require(compiler, "build bvm-native with -tags bee_native_cabi")
    project = tmp_path / "source"
    project.mkdir()
    (project / "serial.c").write_text("""
#include <stdint.h>
#include <stddef.h>
static uint64_t counter;
uint64_t ticket(uint64_t seed, const unsigned char *text, size_t len) {
    return ++counter + seed + len;
}
uint64_t issued(void) { return counter; }
int64_t subtract(int64_t a, int64_t b) { return a - b; }
int32_t echo(int32_t value) { return value; }
""")
    subprocess.run(["cc", "-O2", "-shared", "-fPIC", "serial.c", "-o", "serial.so"],
                   cwd=project, check=True, timeout=30)
    shutil.copyfile(ROOT / "LICENSE", project / "LICENSE")
    (project / "serial.json").write_text(json.dumps({
        "library": "serial.so", "license": "LICENSE",
        "functions": [dict(name=name, symbol=name, type=kind, arity=arity)
                      for name, kind, arity in [("ticket", "u64_text", 2), ("issued", "u64", 0),
                                                ("subtract", "i64", 2), ("echo", "i32", 1)]],
    }))
    source = project / "app.bee"
    source.write_text("""let seeds: List[Int] = read_json(read_input())
let ids = [serial.ticket(n, "Å") for n in seeds]
print write_typed_json(ids)
print serial.issued()
print serial.subtract(-3, 5)
print total([serial.echo(n) for n in seeds])
""", encoding="utf-8")
    hive = tmp_path / "app.hive"
    built = invoke(source, "build", "--target", "hive", "-o", hive,
                   "--native-provider", "serial=serial.json", native_engine=compiler)
    assert not built.returncode, built
    seal = digest(hive)
    shutil.rmtree(project)
    for data, expected in [(b"[]", b"[]\n0\n-8\n0\n"),
                           (b"[0,0,9,0]", b"[3, 4, 14, 6]\n4\n-8\n9\n")]:
        result = replay(Path(compiler), hive, seal, data)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
    for data, expected in [(b"[1,-1]", b"u64"), (b"[2,2147483648]", b"i32")]:
        result = replay(Path(compiler), hive, seal, data)
        assert result.returncode and expected in result.stderr, result


def test_repeated_provider_calls_preserve_sequence_and_wide_sums(tmp_path):
    require(sys.platform == "linux" and platform.machine() in ("x86_64", "aarch64")
            and shutil.which("cc"), "Linux C ABI required")
    compiler = os.getenv("BEE_TEST_PREBUILT_NATIVE_ENGINE") or shutil.which("bvm-native")
    require(compiler, "build bvm-native with -tags bee_native_cabi")
    project = tmp_path / "source"
    project.mkdir()
    (project / "batch.c").write_text("""
#include <stdint.h>
#include <stddef.h>
static unsigned long count;
unsigned long next_ticket(unsigned long seed, const unsigned char *p, size_t len) {
    return ++count + seed + len;
}
unsigned long issued(void) { return count; }
unsigned long wide(void) { return UINT64_MAX; }
int64_t smallest(void) { return INT64_MIN; }
int64_t negate(int64_t a) { return -a; }
int64_t difference(int64_t a, int64_t b) { return a - b; }
int32_t echo(int32_t a) { return a; }
int32_t delta(int32_t a, int32_t b) { return a - b; }
""")
    subprocess.run(["cc", "-O2", "-shared", "-fPIC", "batch.c", "-o", "batch.so"],
                   cwd=project, check=True, timeout=30)
    shutil.copyfile(ROOT / "LICENSE", project / "LICENSE")
    (project / "batch.json").write_text(json.dumps({
        "library": "batch.so", "license": "LICENSE",
        "functions": [dict(name=name, symbol=name, type=kind, arity=arity)
                      for name, kind, arity in [("next_ticket", "u64_text", 2), ("issued", "u64", 0),
                                                ("wide", "u64", 0), ("smallest", "i64", 0),
                                                ("negate", "i64", 1), ("difference", "i64", 2),
                                                ("echo", "i32", 1), ("delta", "i32", 2)]],
    }))
    source = project / "batch.bee"
    source.write_text("""let n: Int = read_json(next_line())
let seed: Int = read_json(next_line())
let data = next_line()
print total([batch.next_ticket(seed, data) for i in steps(n)])
print batch.issued()
print total([batch.wide() for i in steps(n)])
print total([batch.smallest() for i in steps(n)])
print total([batch.negate(4) for i in steps(n)])
print total([batch.difference(3, 10) for i in steps(n)])
print total([batch.echo(seed) for i in steps(n)])
print total([batch.delta(2, 9) for i in steps(n)])
print total([batch.echo(i) for i in steps(n)])
print total([batch.echo(2) for i in steps(n) where i < 3])
""", encoding="utf-8")
    hive = tmp_path / "batch.hive"
    built = invoke(source, "build", "--target", "hive", "-o", hive,
                   "--native-provider", "batch=batch.json", native_engine=compiler)
    assert not built.returncode, built
    seal = digest(hive)
    shutil.rmtree(project)
    for n in (0, 1, 2, 255, 256, 257, 1025):
        seed = 8 if n else -1
        data = f"{n}\n{seed}\nÅ\n".encode()
        result = replay(Path(compiler), hive, seal, data)
        expected = [n*(n+1)//2 + n*(seed+2), n, n*(2**64-1), -n*2**63,
                    -4*n, -7*n, seed*n, -7*n, n*(n-1)//2, min(n, 3)*2]
        assert result.returncode == 0 and not result.stderr, result
        assert list(map(int, result.stdout.splitlines())) == expected
    for seed, error in [(-1, b"u64"), (2**31, b"i32")]:
        result = replay(Path(compiler), hive, seal, f"20\n{seed}\nx\n".encode())
        assert result.returncode and error in result.stderr, result
