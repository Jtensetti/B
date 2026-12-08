"""Checked direct native C string results across standalone Hive and real libraries."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

import pytest

from b_lang import native


def test_native_text_result_uses_real_library_versions_and_checks_boundaries(tmp_path):
    host = platform.machine()
    if sys.platform != "linux" or host not in ("x86_64", "aarch64") or not shutil.which("cc"):
        pytest.skip("direct C ABI requires Linux and a C compiler")
    system = Path(f"/lib/{host}-linux-gnu")
    docs = Path("/usr/share/doc")
    libraries = {
        "sqlite": (system / "libsqlite3.so.0", "sqlite3_libversion", docs / "libsqlite3-0/copyright"),
        "zlib": (system / "libz.so.1", "zlibVersion", docs / "zlib1g/copyright"),
    }
    if any(not lib.is_file() or not license_path.is_file() for lib, _, license_path in libraries.values()):
        if os.environ.get("BEE_REQUIRE_NATIVE_PROVIDER_TEST") == "1":
            pytest.fail("requires distro SQLite and zlib shared objects and licenses")
        pytest.skip("requires distro SQLite and zlib shared objects and licenses")
    project = tmp_path / "project"
    project.mkdir()
    engine = Path(native.engine(cabi=True)).resolve()
    env = {**os.environ, "BVM": str(engine), "B_CACHE_DIR": str(tmp_path / "build-cache")}
    cli = [sys.executable, "-m", "b_lang.cli"]

    def provider(name, filename, symbol, license_file, arity=0):
        manifest = project / f"{name}.json"
        manifest.write_text(json.dumps({
            "library": filename, "license": license_file,
            "functions": [{"name": "version", "symbol": symbol, "type": "text_cstr0", "arity": arity}],
        }), encoding="utf-8")
        return ["--native-provider", f"{name}={manifest}"]

    flags = []
    expected = []
    for alias, (library, symbol, license_path) in libraries.items():
        shutil.copyfile(library, project / library.name)
        license_file = f"{alias}.copyright"
        shutil.copyfile(license_path, project / license_file)
        control = getattr(ctypes.CDLL(str(library)), symbol)
        control.argtypes, control.restype = [], ctypes.c_char_p
        expected.append(control().decode("utf-8"))
        flags.extend(provider(alias, library.name, symbol, license_file))

    bad_c = project / "bounds.c"
    bad_c.write_text(r'''
const char *missing(void) { return 0; }
const char *invalid(void) { return "\xff"; }
const char *empty(void) { return ""; }
const char *multiline(void) { return "one\ntwo"; }
const char *length_limit(void) {
    static const char text[4097] = { [0 ... 4095] = 'x' };
    return text;
}
const char *excessive(void) {
    static const char text[4098] = { [0 ... 4096] = 'x' };
    return text;
}
''', encoding="utf-8")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", "bounds.so", bad_c.name],
                   cwd=project, check=True, timeout=30)
    (project / "bounds.license").write_text("Test code only.\n", encoding="utf-8")

    def build(src, provider_flags, executable, error=None, extra=()):
        output = tmp_path / executable
        checked = subprocess.run([*cli, "build", src, "--target", "hive", "--self-contained",
                                  "--edition", "0.39-preview", *provider_flags, *extra, "-o", output],
                                 cwd=project, env=env, capture_output=True, timeout=60)
        if error is not None:
            assert checked.returncode and error in checked.stderr and not output.exists(), checked
        else:
            assert checked.returncode == 0, checked
        return output

    src = project / "app.bee"
    src.write_text("let version: Int = sqlite.version()\nprint version\n", encoding="utf-8")
    build(src, flags, "invalid-bee-type", b"E_TYPE")
    src.write_text("print sqlite.version(1)\n", encoding="utf-8")
    build(src, provider("sqlite", libraries["sqlite"][0].name, libraries["sqlite"][1], "sqlite.copyright", 1),
          "invalid-manifest", b"text_cstr0 requires zero arguments")
    # Restore the correct signed declaration.
    provider("sqlite", libraries["sqlite"][0].name, libraries["sqlite"][1], "sqlite.copyright")
    src.write_text("let db: Text = sqlite.version()\nlet codec: Text = zlib.version()\n"
                   "print write_typed_json([db, codec])\n", encoding="utf-8")
    cases = project / "versions.bee"
    cases.write_text("".join(
        f"example {alias}.version() == {json.dumps(value)}\n" for alias, value in zip(libraries, expected)
    ), encoding="utf-8")
    app = build(src, flags, "version-report", extra=("--native-examples", cases))
    receipt = hashlib.sha256(app.read_bytes()).hexdigest()
    bad_c.write_text('const char *sqlite3_libversion(void) { return "unapproved"; }\n', encoding="utf-8")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", libraries["sqlite"][0].name, bad_c.name],
                   cwd=project, check=True, timeout=30)
    build(src, flags, "replacement", b"Text result differs",
          extra=("--native-baseline", app, "--native-baseline-sha256", receipt))
    outputs = {}
    src.write_text("print write_typed_json(bounds.version())\n", encoding="utf-8")
    for symbol in ("missing", "invalid", "empty", "multiline", "length_limit", "excessive"):
        extra = ()
        if symbol in ("empty", "multiline"):
            value = "" if symbol == "empty" else "one\ntwo"
            cases.write_text(f"example bounds.version() == {json.dumps(value)}\n", encoding="utf-8")
            extra = ("--native-examples", cases)
        outputs[symbol] = build(src, provider("bounds", "bounds.so", symbol, "bounds.license"), symbol, extra=extra)
    shutil.rmtree(project)

    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "receiver-cache")}

    def run(program):
        return subprocess.run([program], cwd=tmp_path, env=receiver, capture_output=True, timeout=30)

    reported = run(app)
    assert (reported.returncode, reported.stderr) == (0, b""), reported
    assert json.loads(reported.stdout) == expected
    assert hashlib.sha256(app.read_bytes()).hexdigest() == receipt
    for name, value in (("empty", ""), ("multiline", "one\ntwo"), ("length_limit", "x" * 4096)):
        accepted = run(outputs[name])
        assert (accepted.returncode, accepted.stderr) == (0, b""), accepted
        assert json.loads(accepted.stdout) == value
    for name, diagnostic in (("missing", b"returned NULL"), ("invalid", b"invalid UTF-8"),
                             ("excessive", b"exceeds 4096 bytes")):
        rejected = run(outputs[name])
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected
