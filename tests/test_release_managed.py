"""One Linux shipment with .NET Regex, a Rust semver adapter and Apache Commons Codec.

Set BEE_COMMONS_CODEC_JAR to commons-codec:commons-codec:1.18.0 from Maven Central.
The sender needs JPype1, JDK 21, .NET SDK 10, Cargo (syn, serde_json and semver),
PyInstaller and BVM. Require BEE_CLEAN_RECIPIENT=1 for an offline release check.
"""
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from scripts.release_interop import replay


ROOT = Path(__file__).resolve().parents[1]
CODEC = "ba005f304cef92a3dede24a38ad5ac9b8afccf0d8f75839d6c1338634cf7f6e4"

# Check the format of a release record. A 32-byte field alone proves no integrity.
PROGRAM = '''use net:System.Text.RegularExpressions.Regex as rx
use rust:"./versions" as versions
use py:codec_lib as hex
let name = next_line()
let pattern = next_line()
let matches: Bool = rx.IsMatch(name, pattern)
let allowed: Bool = versions.matches(next_line(), "^1.4.0")
let digest: List[Int] = hex.decode(next_line())
print matches and allowed and tally(digest) == 32
'''


def test_release_record_across_three_libraries(tmp_path):
    if not os.getenv("BEE_COMMONS_CODEC_JAR"):
        if os.getenv("BEE_CLEAN_RECIPIENT") == "1":
            pytest.fail("set BEE_COMMONS_CODEC_JAR to the pinned Commons Codec JAR")
        pytest.skip("requires pinned Commons Codec JAR")
    project = tmp_path / "sender"
    src = project / "versions/src"
    src.mkdir(parents=True)
    (src.parent / "Cargo.toml").write_text(
        '[package]\nname = "versions"\nversion = "1.0.0"\nedition = "2021"\n'
        '[dependencies]\nsemver = "=1.0.26"\n', encoding="utf-8")
    (src / "lib.rs").write_text('''pub fn matches(value: &str, rule: &str) -> Result<bool, String> {
    let v = semver::Version::parse(value).map_err(|e| e.to_string())?;
    let req = semver::VersionReq::parse(rule).map_err(|e| e.to_string())?;
    Ok(req.matches(&v))
}
''', encoding="utf-8")
    jar = project / "codec.jar"
    shutil.copyfile(os.environ["BEE_COMMONS_CODEC_JAR"], jar)
    assert sha256(jar.read_bytes()).hexdigest() == CODEC
    (project / "codec.toml").write_text('''jars = ["codec.jar"]
[functions.decode]
class = "org.apache.commons.codec.binary.Hex"
method = "decodeHex"
args = ["String"]
returns = "byte[]"
''', encoding="utf-8")
    jre = project / "jre"
    subprocess.run(["jlink", "--add-modules", "java.base,java.logging,java.management,jdk.unsupported",
                    "--no-header-files", "--no-man-pages", "--strip-debug", "--output", jre],
                   check=True, timeout=90)
    env = {**os.environ, "PYTHONPATH": str(ROOT), "B_CACHE_DIR": str(tmp_path / "sender-cache"),
           "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}

    def cli(*args, data=b"", check=True):
        return subprocess.run([sys.executable, "-m", "b_lang.cli", *args], input=data, capture_output=True,
                              cwd=project, env=env, timeout=300, check=check)

    cli("bind-jvm", "--verify", "codec.toml", "-o", "codec_lib")
    client = project / "release.bee"
    flags = (client, "--strict", "--edition", "0.39-preview")
    for call in ("rx.IsMatch", "versions.matches", "hex.decode"):
        first_arg = "name" if call == "rx.IsMatch" else "next_line()"
        client.write_text(PROGRAM.replace(f"{call}({first_arg}", f"{call}(0"), encoding="utf-8")
        bad = cli("check", *flags, check=False)
        assert bad.returncode == 1 and b"E_TYPE" in bad.stderr and b"expected Text" in bad.stderr, bad
    client.write_text(PROGRAM, encoding="utf-8")
    cli("check", *flags)

    good = b"editor-linux\n^editor-[a-z]+$\n1.4.3\n" + b"ab" * 32 + b"\n"
    cases = (
        (good, b"True\n", b""),
        (good.replace(b"1.4.3", b"2.0.0"), b"False\n", b""),
        (good.replace(b"editor-linux", b"other"), b"False\n", b""),
        (good.replace(b"ab" * 32, b"ab"), b"False\n", b""),
        (good.replace(b"^editor-[a-z]+$", b"["), b"", b".NET: Invalid pattern"),
        (good.replace(b"1.4.3", b"bad.version"), b"", b"Rust ./versions.matches:"),
        (good.replace(b"ab", b"xx"), b"", b"org.apache.commons.codec.DecoderException"),
    )

    def verify(result, output, error):
        assert (result.returncode, result.stdout) == (int(bool(error)), output), result
        if error:
            assert error in result.stderr, result
        else:
            assert not result.stderr, result

    for data, output, error in cases:
        verify(cli("run", *flags, data=data, check=False), output, error)

    probes = {
        "net:System.Text.RegularExpressions.Regex.IsMatch": [["editor-linux", "^editor-[a-z]+$"]],
        "rust:./versions.matches": [["1.4.3", "^1.4.0"], ["bad.version", "^1.4.0"]],
        "py:codec_lib.decode": [["ab"], ["xx"]],
    }
    (project / "probes.json").write_text(json.dumps(probes), encoding="utf-8")
    cli("qualify", client, "--edition", "0.39-preview", "--cases", "probes.json")
    lock = json.loads(client.with_suffix(".bee.api-lock.json").read_bytes())
    assert lock["coverage"] == {"used": 3, "qualified": 3, "without_examples": []}
    java = lock["operations"]["py:codec_lib.decode"]["calls"]
    assert java[1]["error"] == "org.apache.commons.codec.DecoderException"

    hive = tmp_path / "record.hive"
    rows = [{"stdin": data.decode(), "stdout": out.decode()} for data, out, error in cases if not error]
    workflow = project / "cases.json"
    workflow.write_text(json.dumps(rows, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    built = cli("build", *flags, "--target", "hive", "--jvm-runtime", jre, "-o", hive,
                "--workflow-cases", workflow, "--print-workflow-receipt")
    with hive.open("rb") as stream:
        receipt = file_digest(stream, "sha256").hexdigest()
    assert json.loads(built.stdout) == dict(format="bee-hive-workflow-v1", case_count=len(rows),
                                           cases_sha256=sha256(workflow.read_bytes()).hexdigest(),
                                           hive_sha256=receipt)
    with ZipFile(hive) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        files = {f["path"]: f["sha256"] for f in manifest["targets"][0]["files"]}
        assert files["jvm/providers/codec_lib/codec.jar"] == CODEC
        with (jre / "lib/server/libjvm.so").open("rb") as lib:
            assert files["jvm/runtime/lib/server/libjvm.so"] == file_digest(lib, "sha256").hexdigest()
        assert any(p.endswith("/libcoreclr.so") for p in files)
        assert any(p.startswith("hosts/rust-") for p in files)
    shutil.rmtree(project)
    engine = Path(os.environ["BVM"])
    for data, output, error in cases:
        verify(replay(engine, hive, receipt, data, managed=True), output, error)
    denied = replay(engine, hive, "0" * 64, good, managed=True)
    assert denied.returncode == 1 and not denied.stdout and b"SHA-256 mismatch" in denied.stderr
    print(f"record.hive {hive.stat().st_size} bytes, SHA-256 {receipt}, {len(cases)} source/Hive pairs")
