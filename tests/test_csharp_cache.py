"""A compiler may not expose assembly files before the whole build succeeds."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from b_lang import csadapter
from b_lang.types import BError


def test_publish_waits_for_complete_dotnet_host(tmp_path, monkeypatch):
    project, out = tmp_path / "Host.csproj", tmp_path / "cache" / "host"
    monkeypatch.setattr(csadapter, "_dotnet", lambda: "dotnet")
    attempts = []

    def build(args, **_):
        assert not out.exists()
        stage = Path(args[args.index("-o") + 1])
        assert stage.parent == out.parent and stage != out
        (stage / "Host.dll").write_bytes(b"assembly")
        attempts.append(stage)
        if len(attempts) == 1:
            return subprocess.CompletedProcess(args, 1, "", "build failed")
        if len(attempts) == 3:
            (stage / "Host.deps.json").write_text("{}")
            (stage / "Host.runtimeconfig.json").write_text("{}")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(csadapter.subprocess, "run", build)
    for diagnostic in ("build failed", "Incomplete .NET output"):
        with pytest.raises(BError, match=diagnostic):
            csadapter._build(project, out)
        assert not out.exists()
    csadapter._build(project, out)
    assert sorted(p.name for p in out.iterdir()) == ["Host.deps.json", "Host.dll", "Host.runtimeconfig.json"]
    assert not any(stage.exists() for stage in attempts)
    csadapter._build(project, out)
    assert len(attempts) == 3


def test_csharp_commands_share_complete_cache(tmp_path):
    import shutil
    if not shutil.which("dotnet"):
        pytest.skip(".NET SDK not installed")
    provider = tmp_path / "Rates"
    provider.mkdir()
    (provider / "Rates.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>', encoding="utf-8")
    (provider / "Rates.cs").write_text(
        'namespace Price; public static class Rates {public static int For(int n) => 5 * n;}', encoding="utf-8")
    source = tmp_path / "app.bee"
    source.write_text('use cs:"./Rates" as r\nprint r.Rates.For(7)\n', encoding="utf-8")
    command = [sys.executable, "-m", "b_lang.cli", "run", "--strict", "--edition", "0.39-preview", source]
    root = Path(__file__).resolve().parents[1]
    cache = tmp_path / "shared"
    env = {**os.environ, "PYTHONPATH": str(root), "B_CACHE_DIR": str(cache)}
    work = []
    try:
        for _ in range(3):
            work.append(subprocess.Popen(command, cwd=tmp_path, env=env, text=True,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        for process in work:
            stdout, stderr = process.communicate(timeout=150)
            assert (process.returncode, stdout, stderr) == (0, "35\n", ""), stderr
    finally:
        for process in work:
            if process.poll() is None:
                process.kill()
                process.communicate()
    host, = (cache / "cs-v2").glob("host-*/B.CsHost.runtimeconfig.json")
    assert host.with_name("B.CsHost.dll").is_file()
    assert not list((cache / "cs-v2").glob(".build-*"))
