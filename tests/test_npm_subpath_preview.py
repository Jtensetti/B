"""Node package subpaths are explicit, typed Preview imports."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import bpack_node, jsmeta, native
from b_lang.types import BError


@pytest.mark.parametrize("name,root", [
    ("nanoid", "nanoid"), ("@scope/name/feature.js", "@scope/name"),
    ("lodash/fp", "lodash"), ("gl-matrix/cjs/vec2.js", "gl-matrix"),
    ("./local", None), ("/absolute", None), ("example/../other", None),
    ("example/double//slash", None), ("example/more?opt", None),
    ("example/node_modules/elsewhere", None), ("example/end.", None),
    ("example/sub%20path", None), ("@onlyscope/subpath/", None),
])
def test_package_root(name, root):
    assert jsmeta.package_root(name, allow_subpaths=True) == root


def test_preview_seals_named_node_subpath(tmp_path, monkeypatch):
    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    project = tmp_path / "project"
    package = project / "node_modules" / "@fixture" / "labels"
    package.mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({
        "name": "@fixture/labels", "version": "2.1.0", "exports": {
            ".": "./index.cjs", "./labels": "./labels.cjs",
        }, "types": "./index.d.ts",
    }), encoding="utf-8")
    (package / "index.cjs").write_text("exports.label = () => 77;", encoding="utf-8")
    (package / "index.d.ts").write_text("export function label(): number;\n", encoding="utf-8")
    (package / "labels.cjs").write_text("exports.label = s => s + ' ✓';", encoding="utf-8")
    source = project / "main.bee"
    prefix = 'use js:"@fixture/labels/labels" as labels\n'
    source.write_text(prefix + 'print labels.label("räksmörgås")\n', encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    cli = [sys.executable, "-m", "b_lang.cli"]

    def command(action, *args, edition="0.39-preview"):
        strict = ("--strict",) if action in {"check", "run", "build"} else ()
        return subprocess.run([*cli, action, source, *strict, "--edition", edition, *args],
                              cwd=project, capture_output=True, timeout=120)

    missing = command("check")
    assert missing.returncode != 0  # root declaration must not be inferred
    source.write_text(prefix + 'foreign labels.label(Text) -> Text\nprint labels.label("räksmörgås")\n',
                      encoding="utf-8")
    assert command("check", edition="0.38").returncode != 0
    expected = "räksmörgås ✓\n".encode()
    ran = command("run")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, expected, b""), ran
    used = "@fixture/labels/labels.label"
    cases = project / "cases.json"
    cases.write_text(json.dumps({f"js:{used}": [["räksmörgås"], ["蜂"]]}), encoding="utf-8")
    locked = command("qualify", "--cases", str(cases))
    assert locked.returncode == 0 and b"Recorded 1 of 1" in locked.stdout, locked
    verified = command("verify-api", "--require-examples")
    assert verified.returncode == 0, verified
    if sys.platform != "linux":
        return
    pytest.importorskip("PyInstaller")
    engine = native.engine()
    hives = [(tmp_path / "hosted.hive", []), (tmp_path / "node.hive", ["--node-only"])]
    for hive, opts in hives:
        build = command("build", "--target", "hive", "-o", str(hive), *opts)
        assert build.returncode == 0, build
    def receipt(path):
        with path.open("rb") as data:
            return hashlib.file_digest(data, "sha256").hexdigest()

    approved = {hive: receipt(hive) for hive, _ in hives}
    (package / "labels.cjs").write_text("exports.label = s => s + ' !';", encoding="utf-8")
    refused = command("verify-api", "--require-examples")
    assert refused.returncode != 0 and b"E_API_BEHAVIOR" in refused.stderr and used.encode() in refused.stderr, refused
    for hive, opts in hives:
        refused = command("build", "--target", "hive", "-o", str(hive), *opts)
        assert refused.returncode != 0 and b"E_API_BEHAVIOR" in refused.stderr, refused
        assert receipt(hive) == approved[hive]
    shutil.rmtree(project)
    for index, (hive, _) in enumerate(hives):
        result = subprocess.run([engine, "run", hive], cwd=tmp_path,
                                env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / f"cache-{index}")},
                                capture_output=True, timeout=60)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
