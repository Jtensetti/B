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


def _go_snapshot_members(artifact, calls):
    """Return exact per-package cases. A missing key retains the old full-host policy."""
    imports = [s for s in artifact["statements"] if s["op"] == "import" and s["backend"] == "go"]
    if not imports or "foreign_symbols" not in artifact:
        return {}
    aliases = {s.get("name"): s["target"] for s in imports}
    if not all(aliases) or len(aliases) != len(imports):
        return {}
    selected = {path: set() for path in aliases.values()}
    for call in calls:
        if not call.startswith("go:"):
            continue
        owner, _, name = call[3:].rpartition(".")
        if not name.isidentifier():
            return {}
        package, _, namespace = owner.rpartition(".")
        if namespace in {"outputs", "nullable"} and package in selected:
            if owner in selected:  # Both the package and its dotted name are real imports.
                return {}
            owner, name = package, namespace + "." + name
        if owner not in selected:
            return {}
        selected[owner].add(name)

    # A module can escape through a let, argument or container. In non-strict
    # programs calls through that alias can be missing from foreign_symbols.
    # Only skip module references under an exact catalogued attribute chain.
    # Walk the whole BIR, including contracts and nested function bodies.
    pending = [artifact]
    while pending:
        node = pending.pop()
        if isinstance(node, (list, tuple)):
            pending.extend(node)
        if not isinstance(node, dict):
            continue
        if node.get("op") == "attr" and node.get("foreign") in calls:
            ref, names = node, []
            while ref.get("op") == "attr" and len(ref.get("operands", ())) == 1:
                names.append(ref["value"])
                ref = ref["operands"][0]
            if ref.get("op") == "name" and ref.get("value") in aliases:
                path = aliases[ref["value"]]
                if node["foreign"] == f"go:{path}." + ".".join(reversed(names)):
                    continue
        if node.get("op") == "name" and node.get("value") in aliases:
            selected.pop(aliases[node["value"]], None)
        pending.extend(node.values())
    return {path: frozenset(names) for path, names in selected.items()}


# Only merge known standard packages with value-oriented APIs. Local Go
# modules, process state, clocks, files, networking and dynamic calls keep
# independent workers. A combined worker imports all its packages at once.
_GO_VALUE_PACKAGES = frozenset({
    "bufio", "bytes", "cmp", "encoding/ascii85", "encoding/binary", "encoding/hex",
    "hash/adler32", "hash/crc32", "image/color", "math", "math/bits", "math/cmplx",
    "path", "regexp", "sort", "strconv", "strings", "unicode", "unicode/utf16", "unicode/utf8",
})


def _build_go_catalog(root, gometa):
    # Use the selected reader's own catalog source, with the same path
    # stripping and offline policy as the generated Preview workers.
    worker = root / "go-stdlib"
    built = subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w",
                            "-o", str(worker), "."], cwd=gometa.host_directory("go"),
                           env=dict(os.environ, GOWORK="off", CGO_ENABLED="0", GOTOOLCHAIN="local",
                                    GOPROXY="off", GOFLAGS=""), capture_output=True, timeout=300)
    if built.returncode:
        reason = built.stderr.decode("utf-8", "replace")[-800:]
        raise BError("E_GO_NATIVE", f"Go catalog build failed: {reason}")
    return worker.name


def seal_hosts(artifact, stage, *, preview=False, go_native=False, go_linked=False):
    wanted = sorted({(s["backend"], s["target"]) for s in artifact["statements"]
                     if s["op"] == "import" and s["backend"] in {"cs", "go", "net", "rs", "rust"}})
    if go_linked and (not preview or go_native or any(backend != "go" for backend, _ in wanted)):
        raise BError("E_GO_LINKED", "--go-linked requires a Go-only Preview Hive")
    if not wanted:
        return
    root = stage / "hosts"
    root.mkdir()
    manifest = {}
    calls = {s["path"] for s in artifact.get("foreign_symbols", [])}
    selection = _go_snapshot_members(artifact, calls) if preview else {}
    shareable = {}

    def capture(name, binary):
        dest = root / (name + (".exe" if os.name == "nt" else ""))
        shutil.copy2(binary, dest)
        return dest.name

    for index, (backend, path) in enumerate(wanted):
        key = f"{backend}:{path}"
        if backend == "go":
            members = selection.get(path)
            if members == frozenset():
                # Calling go_module() only constructs a lazy package handle.
                continue
            if go_linked:
                if members is None:
                    raise BError("E_GO_LINKED", f"Cannot determine the exact Go calls for {path}")
                from b_lang import gometa
                curated = {row["name"] for row in gometa.manifest()["packages"].get(path, ())}
                if members & curated:
                    member = min(members & curated)
                    raise BError("E_GO_LINKED", f"--go-linked cannot use the catalog function {path}.{member}")
                manifest[key] = "go-linked"
                continue
            registered = None
            if importlib.util.find_spec("b_lang.gometa") is not None:
                from b_lang import gometa
                registered = gometa.manifest()["packages"].get(path)
            if registered is not None:
                ordinary = {row["name"] for row in registered}
                if (members is None or members & ordinary) and "go-stdlib" not in manifest:
                    if go_native:
                        manifest["go-stdlib"] = _build_go_catalog(root, gometa)
                    else:
                        manifest["go-stdlib"] = capture("go-stdlib", gometa.ensure_binary())
                if members is None:
                    # An alias may also reach a generated function with no
                    # foreign_symbols entry. Dotted catalog names (net.url,
                    # crypto.sha256, unicode.utf8) are synthetic, not Go imports.
                    prefix = key + "."
                    dynamic = preview and "." not in path
                    if not dynamic and not any(c.startswith(prefix) and c[len(prefix):] not in ordinary for c in calls):
                        continue
                else:
                    members = members - ordinary
                    if not members:
                        continue
            if members and path in _GO_VALUE_PACKAGES:
                shareable[path] = (index, members)
                continue
            from b_lang import goadapter
            binary = goadapter.host_for_snapshot(path, members=members) if preview else goadapter.host(path)
            manifest[key] = capture(f"go-{index}", binary)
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
    if shareable:
        from b_lang import goadapter
        if len(shareable) == 1:
            path, (index, members) = next(iter(shareable.items()))
            manifest["go:" + path] = capture(f"go-{index}", goadapter.host_for_snapshot(path, members=members))
        else:
            binary = goadapter.combined_snapshot({path: members for path, (_, members) in shareable.items()})
            worker = capture("go-combined", binary)
            for path in shareable:
                manifest["go:" + path] = worker
    (root / "hosts.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
