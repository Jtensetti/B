"""Preserve npm resolution across installation loss, version drift and cache relocation."""
import json
import shutil
import subprocess

import pytest

from b_lang import bpack_node
from b_lang.bpack_node_launch import open_sealed_worker
from b_lang.types import BError


def package(root, name, js, **fields):
    path = root / "node_modules" / name
    path.mkdir(parents=True)
    (path / "index.cjs").write_text(js)
    (path / "package.json").write_text(json.dumps({"name": name, "version": "1.0.0",
                                                    "main": "index.cjs", **fields}))
    return path


def test_relocated_npm_graph_uses_its_own_node_and_dependencies(tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "process.exit(typeof require('node:module').registerHooks === 'function' ? 0 : 1)"]).returncode:
        pytest.skip("Needs Node with synchronous resolution hooks")
    project = tmp_path / "source"
    top = package(project, "@fixture/math", """
    exports.value = () => require('units').n + require('rates').n;
    exports.external = () => require('unarchived').n;
    """, dependencies={"units": "1", "rates": "1"}, optionalDependencies={"absent": "1"})
    package(project, "rates", "exports.n = require('units').n;", peerDependencies={"units": "1"})
    package(project, "units", "exports.n = 2;")
    package(top, "units", "exports.n = 5;")
    (project / "package-lock.json").write_text('{"lockfileVersion":3}')
    stage = tmp_path / "delivery"
    bpack_node.snapshot(project / "program.bee", stage, ["@fixture/math"])
    assert (stage / "node/app/package-lock.json").read_bytes() == (project / "package-lock.json").read_bytes()
    shutil.rmtree(project)
    # A host package can sit in an ancestor of the relocated bundle.
    package(tmp_path, "unarchived", "exports.n = 99;")
    monkeypatch.setenv("PATH", str(tmp_path / "no-node"))
    monkeypatch.setenv("NODE_OPTIONS", "--require=host-injection-that-does-not-exist")
    monkeypatch.setenv("NODE_PATH", str(tmp_path / "node_modules"))
    with open_sealed_worker(stage) as worker:
        def request(message):
            worker.stdin.write(json.dumps({"target": "@fixture/math", **message}) + "\n")
            worker.stdin.flush()
            return json.loads(worker.stdout.readline())

        try:
            assert request({"op": "load"}) == {"ok": True}
            args = {"op": "call", "args": [], "result": ["Int"]}
            assert request({**args, "member": "value"}) == {"ok": True, "value": 7}
            reply = request({**args, "member": "external"})
            assert not reply["ok"] and "outside sealed npm tree" in reply["error"]
        finally:
            worker.stdin.close()


def test_missing_required_transitive_npm_dependency_is_diagnosed(tmp_path):
    package(tmp_path, "rates", "exports.n = 1", dependencies={"missing": "1"})
    with pytest.raises(BError, match="Missing installed npm dependency missing"):
        bpack_node._packages(tmp_path, ["rates"])


def test_sealing_rejects_nonportable_native_addon(tmp_path):
    src = package(tmp_path, "native-addon", "exports.n = 1")
    (src / "binding.node").write_bytes(b"native")
    with pytest.raises(BError, match="native npm addon"):
        bpack_node._copy_package(src, tmp_path / "out")


def test_builtin_only_snapshot_retains_the_anchor_without_npm_packages(tmp_path, monkeypatch):
    # The archive recreates regular files and their parents. Empty directories
    # are not records, so the guard needs this file even with zero npm packages.
    from pathlib import Path
    monkeypatch.setattr(bpack_node, "_node_executable", lambda: (Path(__file__), "test"))
    stage = tmp_path / "stage"
    bpack_node.snapshot(tmp_path / "app.bee", stage, ["node:path/posix"])
    node = stage / "node"
    metadata = json.loads((node / "snapshot.json").read_bytes())
    assert metadata["packages"] == {}
    assert (node / metadata["anchor"]).is_file()
