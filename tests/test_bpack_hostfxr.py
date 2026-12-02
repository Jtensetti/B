"""Preserve the framework and loader chosen by the original dotnet muxer."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from b_lang.bpack_host_build import _copy_fxr, _dotnet_host


def test_unknown_loader_retains_installed_versions(tmp_path):
    sdk, private = tmp_path / "source", tmp_path / "sealed"
    for version in ("8.0.1", "10.0.1"):
        binary = sdk / "host/fxr" / version / "hostfxr.dll"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(version.encode())
    _copy_fxr(sdk, private, str(tmp_path / "gone/hostfxr.dll"))
    assert sorted(p.name for p in (private / "host/fxr").iterdir()) == ["10.0.1", "8.0.1"]


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="requires an installed .NET SDK")
def test_relocated_runtime_uses_the_captured_loader(tmp_path):
    sdk = subprocess.check_output(["dotnet", "--version"], text=True).strip()
    major = int(sdk.split(".")[0])
    project = tmp_path / "program"
    project.mkdir()
    config = project / "Probe.csproj"
    config.write_text(f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                      f'<TargetFramework>net{major}.0</TargetFramework><OutputType>Exe</OutputType>'
                      f'</PropertyGroup></Project>', encoding="utf-8")
    (project / "Program.cs").write_text(
        'using System; using System.Diagnostics; using System.IO; using System.Text.Json;\n'
        'string loader = "";\n'
        'try { foreach (ProcessModule m in Process.GetCurrentProcess().Modules) {\n'
        '  if (Path.GetFileNameWithoutExtension(m.FileName).ToLowerInvariant() is "hostfxr" or "libhostfxr")'
        ' { loader = m.FileName; break; } } }\n'
        'catch (Exception e) when (e is NotSupportedException or System.ComponentModel.Win32Exception or InvalidOperationException or UnauthorizedAccessException or IOException) {}\n'
        'Console.Write(JsonSerializer.Serialize(new { value = Math.Abs(-47), framework = typeof(object).Assembly.Location, loader }));',
        encoding="utf-8",
    )
    hosts = tmp_path / "payload/hosts"
    hosts.mkdir(parents=True)
    launch = _dotnet_host(config, hosts / "application", hosts)
    original = json.loads(subprocess.check_output(["dotnet", hosts / launch[1]]))
    shutil.rmtree(project)
    destination = tmp_path / "moved runtime"
    hosts.rename(destination)
    private = destination / "dotnet"
    result = json.loads(subprocess.check_output([destination / item for item in launch], cwd=destination,
                        env={**os.environ, "PATH": "", "DOTNET_ROOT": str(private), "DOTNET_MULTILEVEL_LOOKUP": "0"}))
    assert result["value"] == original["value"] == 47
    assert Path(result["framework"]).resolve().is_relative_to(private.resolve())
    dirs = sorted(p.name for p in (private/"host/fxr").iterdir() if p.is_dir())
    installed = Path(original["framework"]).resolve().parents[3] / "host/fxr"
    if original["loader"] and Path(original["loader"]).resolve().parent.parent == installed:
        assert result["loader"]
        assert Path(result["loader"]).resolve().is_relative_to(private.resolve())
        assert dirs == [Path(original["loader"]).parent.name]
    else:
        assert dirs == sorted(p.name for p in installed.iterdir() if p.is_dir())
    before = sum(p.stat().st_size for p in installed.rglob("*") if p.is_file())
    after = sum(p.stat().st_size for p in (private/"host/fxr").rglob("*") if p.is_file())
    print(f"loader bytes {before} -> {after}; observed native loader {bool(original['loader'])}; versions {dirs}")
