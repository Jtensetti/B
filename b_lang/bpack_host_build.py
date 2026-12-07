"""Capture the native workers used by the selected edition, inside its compiler process."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

import b_lang
from b_lang.types import BError


# Ask the running host which framework and loader it actually mapped. Some
# platforms cannot enumerate native modules; an empty path selects the full
# loader directory, as in previous B releases.
_RUNTIME_PROBE = """
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;

string loader = "";
try {
    if (OperatingSystem.IsMacOS()) {
        uint count = Dyld.ImageCount();
        for (uint i = 0; i < count; i++) {
            string filename = Marshal.PtrToStringUTF8(Dyld.ImageName(i)) ?? "";
            if (Path.GetFileName(filename) == "libhostfxr.dylib") {
                loader = filename;
                break;
            }
        }
    } else {
        using var process = Process.GetCurrentProcess();
        foreach (ProcessModule module in process.Modules) {
            string filename = module.FileName;
            if (Path.GetFileName(filename).ToLowerInvariant() is "hostfxr.dll" or "libhostfxr.so") {
                loader = filename;
                break;
            }
        }
    }
} catch (Exception e) when (e is NotSupportedException or System.ComponentModel.Win32Exception or InvalidOperationException or UnauthorizedAccessException or IOException or DllNotFoundException or EntryPointNotFoundException) {}
Console.OutputEncoding = new System.Text.UTF8Encoding(false);
Console.Write(JsonSerializer.Serialize(new[] {typeof(object).Assembly.Location, loader}));

static class Dyld {
    [DllImport("/usr/lib/libSystem.B.dylib", EntryPoint = "_dyld_image_count")]
    internal static extern uint ImageCount();
    [DllImport("/usr/lib/libSystem.B.dylib", EntryPoint = "_dyld_get_image_name")]
    internal static extern IntPtr ImageName(uint index);
}
"""


def _copy_fxr(sdk, private, loaded):
    root = (sdk / "host/fxr").resolve(strict=True)
    target = private / "host/fxr"
    if loaded:
        try:
            file = Path(loaded).resolve(strict=True)
        except (OSError, RuntimeError):
            file = None
        if file is not None and file.parent.parent == root and file.is_file() and file.name.lower() in (
                "hostfxr.dll", "libhostfxr.so", "libhostfxr.dylib"):
            destination = target / file.parent.name
            if not destination.exists():
                shutil.copytree(file.parent, destination)
            return
    shutil.copytree(root, target, dirs_exist_ok=True)


def _dotnet_host(project, dest, root):
    """Ship the runtime the archived host actually selects on the sealing machine."""
    _publish(project, dest, ["--self-contained", "false", "-p:UseAppHost=false"])
    runtimeconfig = dest / (project.stem + ".runtimeconfig.json")
    tfm = json.loads(runtimeconfig.read_text(encoding="utf-8"))["runtimeOptions"]["tfm"]
    # A probe launched with the host's runtimeconfig uses the SDK's own runtime
    # selection (including patch roll-forward). Only that shared framework is needed.
    probe = root.parent.parent / ("runtime-probe-" + tfm)
    probe.mkdir(exist_ok=True)
    (probe / "probe.csproj").write_text(
        f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>{tfm}</TargetFramework>'
        '<OutputType>Exe</OutputType></PropertyGroup></Project>', encoding="utf-8")
    (probe / "Program.cs").write_text(_RUNTIME_PROBE, encoding="utf-8")
    _publish(probe / "probe.csproj", probe.parent / ("probe-bin-" + tfm), ["-p:UseAppHost=false"])
    done = subprocess.run(["dotnet", "exec", "--runtimeconfig", str(runtimeconfig),
                           str(probe.parent / ("probe-bin-" + tfm) / "probe.dll")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if done.returncode:
        raise BError("E_BPACK_HOST", f"Could not locate the .NET runtime: {done.stderr[-1500:]}")
    framework_file, loaded_fxr = json.loads(done.stdout)
    framework = Path(framework_file).resolve(strict=True).parent
    if framework.parent.name != "Microsoft.NETCore.App" or framework.parent.parent.name != "shared":
        raise BError("E_BPACK_HOST", f"Unrecognised .NET runtime layout at {framework}")
    sdk = framework.parents[2]
    loader = "dotnet.exe" if os.name == "nt" else "dotnet"
    private = root / "dotnet"
    if not private.exists():
        private.mkdir()
        shutil.copy2(sdk / loader, private / loader)
    _copy_fxr(sdk, private, loaded_fxr)
    selected = private / framework.relative_to(sdk)
    if not selected.exists():
        shutil.copytree(framework, selected)
    return [f"dotnet/{loader}", f"{dest.name}/{project.stem}.dll"]


def _publish(project, dest, options):
    done = subprocess.run(["dotnet", "publish", str(project), "-c", "Release", *options, "-o", str(dest),
                           "--nologo", "-v", "q"], capture_output=True, text=True, timeout=900)
    if done.returncode:
        raise BError("E_BPACK_HOST", f"Could not publish {project.name}: {(done.stdout + done.stderr)[-1800:]}")


def seal_hosts(artifact, stage, *, preview=False):
    wanted = sorted({(s["backend"], s["target"]) for s in artifact["statements"]
                     if s["op"] == "import" and s["backend"] in {"cs", "go", "net", "rs", "rust"}})
    if not wanted:
        return
    root = stage / "hosts"
    root.mkdir()
    manifest = {}
    calls = {s["path"] for s in artifact.get("foreign_symbols", [])}

    def capture(name, binary):
        dest = root / (name + (".exe" if os.name == "nt" else ""))
        shutil.copy2(binary, dest)
        return dest.name

    for index, (backend, path) in enumerate(wanted):
        key = f"{backend}:{path}"
        if backend == "go":
            registered = None
            if importlib.util.find_spec("b_lang.gometa") is not None:
                from b_lang import gometa
                registered = gometa.manifest()["packages"].get(path)
            if registered is not None:
                if "go-stdlib" not in manifest:
                    manifest["go-stdlib"] = capture("go-stdlib", gometa.ensure_binary())
                ordinary = {f"{key}.{row['name']}" for row in registered}
                if not any(c.startswith(key + ".") and c not in ordinary for c in calls):
                    continue
            from b_lang import goadapter
            build_go = goadapter.host_for_snapshot if preview else goadapter.host
            manifest[key] = capture(f"go-{index}", build_go(path))
        elif backend == "rust":
            from b_lang import rustadapter
            manifest[key] = capture(f"rust-{index}", rustadapter.host(path))
        elif backend == "rs":
            if "rs-stdlib" not in manifest:
                from b_lang import rsmeta
                manifest["rs-stdlib"] = capture("rs-stdlib", rsmeta.ensure_binary())
        else:
            host_name = "B.CsHost" if backend == "cs" else "B.NetHost"
            if backend not in manifest:
                project = Path(b_lang.__file__).resolve().parents[1] / "dotnet" / host_name / (host_name + ".csproj")
                manifest[backend] = _dotnet_host(project, root / host_name, root)
            if backend == "cs":
                from b_lang import csadapter
                project = csadapter.resolve(path)
                dest = root / f"lib-{index}"
                _publish(project, dest, ["--self-contained", "false"])
                dll = dest / csadapter.assembly(path).name
                if not dll.is_file():
                    raise BError("E_BPACK_HOST", f"Missing published C# assembly {dll.name}")
                manifest[key] = dll.relative_to(root).as_posix()
    (root / "hosts.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
