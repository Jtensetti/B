"""C# identifiers are validated and round-trip exactly over the hosted bridge."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")


def test_csharp_guid_input_output_and_offline_hive(tmp_path):
    if sys.platform != "linux" or not shutil.which("go"):
        pytest.skip("requires the Linux Hive builder and Go")
    pytest.importorskip("PyInstaller")
    from b_lang import native

    project = tmp_path / "source"
    target = project / "Identifiers"
    target.mkdir(parents=True)
    (target / "Identifiers.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
        '</PropertyGroup></Project>',
        encoding="utf-8",
    )
    (target / "Identifier.cs").write_text("""
public static class Identifier
{
    public static Guid Read(string input) => Guid.Parse(input);
    public static Guid? Default(Guid? value) => value;
    public static Guid[] Both(Guid first, Guid second) => new[] { first, second };
    public static string Describe(Guid value) => Convert.ToHexString(value.ToByteArray());
}
""", encoding="utf-8")
    use = 'use cs:"./Identifiers" as c\n'
    program = project / "ids.bee"
    identifier = "00112233-4455-6677-8899-aabbccddeeff"
    zero = "00000000-0000-0000-0000-000000000000"
    main = use + f'''
let id: Text = c.Identifier.Read("{identifier.upper()}")
let missing: Option[Text] = c.Identifier.Default(none)
let all: List[Text] = c.Identifier.Both(id, "{zero}")
print id
print c.Identifier.Describe(id)
print c.Identifier.Describe("{identifier.upper()}")
print missing ?? "missing"
print c.Identifier.Default("{zero}") ?? "missing"
print all[1]
'''
    expected = f"{identifier}\n33221100554477668899AABBCCDDEEFF\n33221100554477668899AABBCCDDEEFF\nmissing\n{zero}\n{zero}\n"
    command = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def invoke(action, *args):
        return subprocess.run([*command, action, program, "--strict", "--edition", "0.39-preview", *args],
                              cwd=project, env=env, capture_output=True, text=True, timeout=180)

    program.write_text(use + "print c.Identifier.Describe(123)\n", encoding="utf-8")
    wrong_type = invoke("check")
    assert wrong_type.returncode and "expected Text" in wrong_type.stderr, wrong_type
    program.write_text(use + 'print c.Identifier.Describe("not-a-guid")\n', encoding="utf-8")
    wrong_text = invoke("run")
    assert wrong_text.returncode and not wrong_text.stdout and "System.Guid" in wrong_text.stderr, wrong_text

    program.write_text(main, encoding="utf-8")
    live = invoke("run")
    assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
    archive = tmp_path / "identifiers.hive"
    built = invoke("build", "--target", "hive", "-o", archive)
    assert built.returncode == 0, built
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    replay = subprocess.run(
        [engine, "run", archive], cwd=tmp_path,
        env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "recipient-cache")},
        capture_output=True, text=True, timeout=120,
    )
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay
