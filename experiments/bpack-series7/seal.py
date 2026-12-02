"""Seal the fixed sources once on each native producer. Keep failures for assembly."""

import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    CASES,
    HERE,
    REPO,
    SEAL_NODE,
    SEAL_PYTHON,
    digest,
    lane,
    native_target,
    provenance,
    require,
    write,
)


from profiles import PROFILES, Profile


def checked(*args, **kwargs):
    return subprocess.check_output(
        args, text=True, stderr=subprocess.STDOUT, **kwargs
    ).strip()


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    label = lane()
    os_id, arch = native_target(label)
    record = dict(
        provenance(),
        lane=label,
        python=platform.python_version(),
        node=checked("node", "--version"),
        packages={},
        libraries={},
        tools={},
        selector=False,
    )
    for distribution in ("numpy", "scipy", "pandas", "pyinstaller"):
        try:
            record["libraries"][distribution] = importlib.metadata.version(distribution)
        except importlib.metadata.PackageNotFoundError:
            record["libraries"][distribution] = None
    write(out / "seal.json", record)
    require(
        sys.version_info[:3] == SEAL_PYTHON and record["node"] == SEAL_NODE,
        "producer runtime mismatch",
    )
    require(
        checked("node", "-p", "process.arch")
        == {"amd64": "x64", "arm64": "arm64"}[arch],
        "producer Node architecture",
    )
    vm = out / ("bvm.exe" if os.name == "nt" else "bvm")
    native = REPO / "b_lang/nativevm"
    env = dict(os.environ, CGO_ENABLED="0", GOTOOLCHAIN="local", GOPROXY="off")
    require(
        checked("go", "env", "GOOS", "GOARCH").splitlines() == [os_id, arch],
        "producer Go architecture",
    )
    engines = json.loads((HERE / "engines.json").read_bytes())
    registered = engines["platforms"][label]
    source = Path(os.environ["BPACK_ENGINE_DIR"]) / vm.name
    require(digest(source) == registered["sha256"], "unexpected native engine")
    license_file = source.with_name("LICENSE-zstd")
    require(digest(license_file) == registered["license_sha256"], "unexpected native engine license")
    shutil.copyfile(license_file, out / license_file.name)
    shutil.copyfile(source, vm)
    vm.chmod(0o755)
    record["engine"] = digest(vm)
    record["engine_build_run"] = engines["build_run_id"]
    record["engine_artifact"] = registered["artifact_id"]
    checked(sys.executable, "-I", str(HERE / "test_profiles.py"),
            env=dict(os.environ, BVM=str(vm)))
    record["storage_controls"] = True
    tests = [
        "TestBundleFallbackOrdering",
        "TestCombineSelectsLocalTargetAndPreservesPreviousOutputOnFailure",
    ]
    events = checked(
        "go",
        "test",
        "-mod=vendor",
        "-count=1",
        "-json",
        "-run",
        "^(" + "|".join(tests) + ")$",
        ".",
        cwd=native,
        env=env,
    )
    passed = {
        x.get("Test")
        for x in map(json.loads, events.splitlines())
        if x.get("Action") == "pass"
    }
    record["selector"] = set(tests).issubset(passed)
    for name, args in {
        "go": ["go", "version"],
        "rust": ["rustc", "-vV"],
        "dotnet": ["dotnet", "--version"],
    }.items():
        record["tools"][name] = checked(*args)
    write(out / "seal.json", record)
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "source"
        shutil.copytree(HERE / "fixtures", project)
        shutil.copytree(
            REPO / "experiments/node-interop/node_modules", project / "node_modules"
        )
        for name in CASES:
            profile = PROFILES[name]
            dest = out / (name + ".bpack")
            args = (
                [str(vm), "build", name + ".bee", "--target", "bpack", "-o", str(dest)]
                if profile is Profile.PORTABLE
                else [
                    sys.executable,
                    "-m",
                    "b_lang.cli",
                    "build",
                    name + ".bee",
                    "--target",
                    "bpack",
                    "--storage",
                    profile.storage,
                    "-o",
                    str(dest),
                ]
            )
            if name == "dynamic":
                args += ["--include-python", "taxonomy_plugins"]
            try:
                status = subprocess.run(
                    args,
                    cwd=project,
                    env=dict(
                        os.environ,
                        BVM=str(vm),
                        B_CACHE_DIR=str(Path(tmp) / "b-cache"),
                        PYTHONPATH=str(REPO),
                        PYTHONUTF8="1",
                    ),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    timeout=1200,
                )
                require(status.returncode == 0, status.stdout[-6000:])
                record["packages"][name] = {
                    "sha256": digest(dest),
                    "bytes": dest.stat().st_size,
                }
            except Exception as exc:
                record["packages"][name] = {"error": str(exc)}
            write(out / "seal.json", record)
            print(name, record["packages"][name], flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
