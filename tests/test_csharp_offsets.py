"""C# DateTimeOffset carries its exact offset and tick precision through Bee."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")


def test_csharp_offsets_keep_their_ticks_and_offset(tmp_path):
    project = tmp_path / "source"
    target = project / "Times"
    target.mkdir(parents=True)
    (target / "Times.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
        '</PropertyGroup></Project>', encoding="utf-8")
    (target / "Times.cs").write_text("""
using System.Text.Json;

public static class Clock
{
    public static DateTimeOffset Read(string input)
    {
        using var document = JsonDocument.Parse(input);
        return document.RootElement.GetDateTimeOffset();
    }

    public static DateTimeOffset Tick(DateTimeOffset value) => value.AddTicks(1);
    public static DateTimeOffset? Optional(DateTimeOffset? value) => value;
    public static DateTimeOffset[] Both(DateTimeOffset first, DateTimeOffset second) => new[] { first, second };
}
""", encoding="utf-8")
    use = 'use cs:"./Times" as c\n'
    program = project / "times.bee"
    offset = "2026-03-29T01:59:59.9999999+05:45"
    other = "2026-10-25T01:30:00.0102030-03:30"
    command = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def invoke(action, *args):
        return subprocess.run([*command, action, program, "--strict", "--edition", "0.39-preview", *args],
                              cwd=project, env=env, capture_output=True, text=True, timeout=180)

    program.write_text(use + "print c.Clock.Tick(123)\n", encoding="utf-8")
    wrong_type = invoke("check")
    assert wrong_type.returncode and "expected Text" in wrong_type.stderr, wrong_type
    for invalid in ("2026-03-29T01:59:59.9999999", "2026-03-29T01:59:59.99999991+05:45",
                    "2026-03-29T01:59:59.9999999+18:00"):
        program.write_text(use + f'print c.Clock.Tick("{invalid}")\n', encoding="utf-8")
        rejected = invoke("run")
        assert rejected.returncode and not rejected.stdout and "round-trip DateTimeOffset" in rejected.stderr, rejected

    encoded = json.dumps(json.dumps(offset))
    program.write_text(use + f'''
let timestamp: Text = c.Clock.Read({encoded})
print timestamp
print c.Clock.Tick(timestamp)
print c.Clock.Optional(none) ?? "missing"
print c.Clock.Optional("{other}") ?? "missing"
let both: List[Text] = c.Clock.Both(timestamp, "{other}")
print both[1]
''', encoding="utf-8")
    expected = f"{offset}\n2026-03-29T02:00:00.0000000+05:45\nmissing\n{other}\n{other}\n"
    live = invoke("run")
    assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
    if sys.platform != "linux" or not shutil.which("go"):
        return
    pytest.importorskip("PyInstaller")
    from b_lang import native

    archive = tmp_path / "offsets.hive"
    built = invoke("build", "--target", "hive", "-o", archive)
    assert built.returncode == 0, built
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    replay = subprocess.run([engine, "run", archive], cwd=tmp_path,
                            env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "recipient-cache")},
                            capture_output=True, text=True, timeout=120)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay
