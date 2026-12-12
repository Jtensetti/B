"""A .bpack seals Go, Rust and C# hosts and runs with no toolchain on PATH."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / "experiments" / "sibling" / "task-a"
NEEDED = ["go", "cargo", "dotnet", "node"]

pytestmark = pytest.mark.skipif(any(shutil.which(t) is None for t in NEEDED),
                                reason="needs Go, Rust, .NET and Node to seal")


def test_five_ecosystem_package_runs_without_toolchains(tmp_path):
    pytest.importorskip("PyInstaller")
    node_modules = next((p for p in [ROOT / "experiments" / "node-interop" / "node_modules"] if p.is_dir()), None)
    if node_modules is None or not (node_modules / "fastest-levenshtein").is_dir():
        pytest.skip("fastest-levenshtein is not installed")
    project = tmp_path / "project"
    shutil.copytree(TASK / "libs", project / "libs")
    shutil.copytree(node_modules, project / "node_modules")
    shutil.copy(TASK / "reference" / "build.bee", project / "main.bee")
    engine_dir = tmp_path / "engine"
    engine_dir.mkdir()
    bvm = engine_dir / ("bvm.exe" if os.name == "nt" else "bvm")
    subprocess.run(["go", "build", "-trimpath", "-o", str(bvm), "."], cwd=ROOT / "b_lang" / "nativevm",
                   env={**os.environ, "CGO_ENABLED": "0"}, check=True)
    package = tmp_path / "app.bpack"
    subprocess.run([sys.executable, "-m", "b_lang.cli", "build", "main.bee", "--target", "bpack", "-o", str(package)],
                   cwd=project, env={**os.environ, "BVM": str(bvm)}, check=True)
    # The Python calendar shares a namespace with compiled host projects.
    # Their build trees must stay on the sender.
    with ZipFile(package) as archive:
        manifest = json.loads(archive.read("bpack.json"))
    paths = [f["path"] for f in manifest["targets"][0]["files"]]
    for name in ("tariff", "geo", "Tax"):
        assert not any(path.startswith(f"python/_internal/libs/{name}/") for path in paths)
    shutil.rmtree(project)
    sys.path.insert(0, str(TASK))
    import oracle
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    done = subprocess.run([str(bvm), "run", str(package)], input=json.dumps(oracle.data(0)) + "\n",
                          capture_output=True, text=True, cwd=run_dir, timeout=600,
                          env={"PATH": str(engine_dir), "HOME": str(run_dir), "BPACK_CACHE": str(run_dir / "cache"),
                               **({"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" else {})})
    assert done.returncode == 0, done.stderr[-2000:]
    got, want = json.loads(done.stdout), oracle.expected(0)
    assert sorted(got["unknown"]) == want["unknown"]
    for key, quote in want["quotes"].items():
        assert got["quotes"][key]["delivery"] == quote["delivery"]
        assert abs(got["quotes"][key]["price"] - quote["price"]) <= 0.02
