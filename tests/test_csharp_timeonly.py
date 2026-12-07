"""Preview preserves local clock time without introducing dates or offsets."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


def test_preview_csharp_timeonly_and_source_free_hive(tmp_path):
    if not shutil.which("dotnet"):
        pytest.skip("needs .NET")
    project = tmp_path / "source"
    provider = project / "Clock"
    provider.mkdir(parents=True)
    (provider / "Clock.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
        '</PropertyGroup></Project>', encoding="utf-8")
    (provider / "Clock.cs").write_text("""
public static class Clock
{
    public static TimeOnly Later(TimeOnly value, int minutes) => value.AddMinutes(minutes);
    public static TimeOnly? Optional(TimeOnly? value) => value;
    public static TimeOnly[] Pair(TimeOnly first, TimeOnly second) => new[] { first, second };
}
""", encoding="utf-8")
    src = project / "clock.bee"
    imports = 'use cs:"./Clock" as c\n'
    cmd = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def call(action, *args, edition="0.39-preview"):
        return subprocess.run([*cmd, action, src, "--strict", "--edition", edition, *args],
                              cwd=project, env=env, capture_output=True, timeout=160)

    src.write_text(imports + 'print c.Clock.Later(15, 5)\n', encoding="utf-8")
    checked = call("check")
    assert checked.returncode and b"expected Text" in checked.stderr, checked
    for invalid in ("24:00:00", "12:01:00Z", "12:01:00+02:00", "2026-03-29T02:00:00"):
        src.write_text(imports + f"print c.Clock.Later({json.dumps(invalid)}, 1)\n", encoding="utf-8")
        failed = call("run")
        assert failed.returncode and not failed.stdout and b"TimeOnly" in failed.stderr, failed

    src.write_text(imports + '''
let midnight: Text = c.Clock.Later("23:55:01.1234567", 5)
print midnight
print c.Clock.Optional(none) ?? "missing"
let pair: List[Text] = c.Clock.Pair("12:03:04.1000000", "00:00:00.0000001")
print pair[0]
print pair[1]
''', encoding="utf-8")
    expected = b"00:00:01.1234567\nmissing\n12:03:04.1000000\n00:00:00.0000001\n"
    live = call("run")
    assert (live.returncode, live.stdout, live.stderr) == (0, expected, b""), live
    old = call("check", edition="0.38")
    assert old.returncode and not old.stdout and b"E_IMPORT:" in old.stderr, old

    if sys.platform == "linux" and shutil.which("go"):
        pytest.importorskip("PyInstaller")
        from b_lang import native

        hive = tmp_path / "clock.hive"
        packed = call("build", "--target", "hive", "-o", str(hive))
        assert packed.returncode == 0, packed
        engine = Path(native.engine()).resolve()
        shutil.rmtree(project)
        replay = subprocess.run([engine, "run", hive], cwd=tmp_path,
                                env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")},
                                capture_output=True, timeout=120)
        assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, b""), replay
