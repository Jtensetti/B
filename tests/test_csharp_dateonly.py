"""DateOnly crosses the C# boundary as a date, without time or offset."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")


def test_csharp_date_only_survives_packaging(tmp_path):
    project = tmp_path / "source"
    target = project / "Dates"
    target.mkdir(parents=True)
    (target / "Dates.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
        '</PropertyGroup></Project>', encoding="utf-8")
    (target / "Dates.cs").write_text("""
public static class Calendar
{
    public static DateOnly Shift(DateOnly value, int days) => value.AddDays(days);
    public static DateOnly? Optional(DateOnly? value) => value;
    public static DateOnly[] Both(DateOnly first, DateOnly second) => new[] { first, second };
}
""", encoding="utf-8")
    use = 'use cs:"./Dates" as c\n'
    program = project / "dates.bee"
    command = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def invoke(action, *args, edition="0.39-preview"):
        return subprocess.run([*command, action, program, "--strict", "--edition", edition, *args],
                              cwd=project, env=env, capture_output=True, text=True, timeout=180)

    program.write_text(use + "print c.Calendar.Shift(123, 1)\n", encoding="utf-8")
    wrong_type = invoke("check")
    assert wrong_type.returncode and "expected Text" in wrong_type.stderr, wrong_type
    for invalid in ("1900-02-29", "2026-2-03", " 2026-02-03", "2026-02-03T00:00:00Z", "0000-01-01"):
        program.write_text(use + f"print c.Calendar.Shift({json.dumps(invalid)}, 1)\n", encoding="utf-8")
        rejected = invoke("run")
        assert rejected.returncode and not rejected.stdout and "DateOnly" in rejected.stderr, rejected

    program.write_text(use + '''
let before: Text = c.Calendar.Shift("1900-02-28", 1)
let leap: Text = c.Calendar.Shift("2000-02-28", 1)
print before
print leap
print c.Calendar.Shift("2026-03-29", 1)
print c.Calendar.Optional(none) ?? "missing"
print c.Calendar.Optional("0001-01-01") ?? "missing"
let both: List[Text] = c.Calendar.Both(leap, "9999-12-31")
print both[1]
''', encoding="utf-8")
    expected = "1900-03-01\n2000-02-29\n2026-03-30\nmissing\n0001-01-01\n9999-12-31\n"
    live = invoke("run")
    assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
    old = invoke("check", edition="0.38")
    assert old.returncode == 1 and not old.stdout, old
    assert "E_IMPORT: cs package ./Dates has no function B can type" in old.stderr, old

    if sys.platform != "linux" or not shutil.which("go"):
        return
    pytest.importorskip("PyInstaller")
    from b_lang import native

    archive = tmp_path / "dates.hive"
    built = invoke("build", "--target", "hive", "-o", archive)
    assert built.returncode == 0, built
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    replay = subprocess.run([engine, "run", archive], cwd=tmp_path,
                            env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "recipient-cache")},
                            capture_output=True, text=True, timeout=120)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay
