"""C# provider inputs and transitive managed assemblies must survive the bridge."""
from contextlib import redirect_stdout
import io
import shutil

import pytest

from b_lang.compiler import compile_b
from b_lang.csadapter import _digest


def test_csharp_provider_key_changes_for_lock_and_inherited_configuration(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "Lib.csproj").write_text("<Project />")
    initial = _digest(project, provider=True)
    (project / "packages.lock.json").write_text('{"version":1,"dependencies":{}}')
    locked = _digest(project, provider=True)
    assert locked != initial
    (project / "packages.lock.json").write_text('{"version":1,"dependencies":{"net10.0":{}}}')
    changed = _digest(project, provider=True)
    assert changed != locked
    (tmp_path / "Directory.Packages.props").write_text("<Project />")
    central = _digest(project, provider=True)
    assert central != changed
    (tmp_path / "NuGet.Config").write_text("<configuration />")
    assert _digest(project, provider=True) != central


@pytest.mark.skipif(shutil.which("dotnet") is None, reason=".NET SDK not installed")
def test_typed_provider_resolves_its_managed_dependency(tmp_path, monkeypatch):
    libs = tmp_path / "Libraries"
    libs.mkdir()
    (libs / "Libraries.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>'
    )
    (libs / "Format.cs").write_text(
        'public static class Format { public static string Code(int n) => "helper:" + n; }'
    )
    provider = tmp_path / "Provider"
    provider.mkdir()
    (provider / "Provider.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework></PropertyGroup>'
        '<ItemGroup><ProjectReference Include="../Libraries/Libraries.csproj" /></ItemGroup></Project>'
    )
    (provider / "Adapter.cs").write_text(
        'public static class Adapter { public static string Code(int n) => Format.Code(n); }'
    )
    monkeypatch.setenv("B_PROGRAM_DIR", str(tmp_path))
    def run():
        result = compile_b(
            'use cs:"./Provider" as provider\nlet code: Text = provider.Adapter.Code(23)\nprint code\n',
            strict=True,
        )
        out = io.StringIO()
        with redirect_stdout(out):
            exec(result.code, {"__name__": "__b_test__"})
        return out.getvalue()

    assert run() == "helper:23\n"
    (libs / "Format.cs").write_text(
        'public static class Format { public static string Code(int n) => "updated:" + n; }'
    )
    assert run() == "updated:23\n"



def test_csharp_provider_key_follows_literal_transitive_projects(tmp_path):
    folders = [tmp_path / name for name in ("Provider", "Middle", "Library")]
    for directory in folders:
        directory.mkdir()
    for i, directory in enumerate(folders):
        reference = ""
        if i < len(folders) - 1:
            next_name = folders[i + 1].name
            reference = f'<ItemGroup><ProjectReference Include="..\\{next_name}\\{next_name}.csproj" /></ItemGroup>'
        (directory / f"{directory.name}.csproj").write_text(f"<Project>{reference}</Project>")
    leaf = folders[2] / "Code.cs"
    leaf.write_text("first")
    first = _digest(folders[0], provider=True)
    leaf.write_text("second")
    updated = _digest(folders[0], provider=True)
    assert updated != first
    (folders[2] / "Directory.Build.props").write_text("<Project />")
    assert _digest(folders[0], provider=True) != updated
