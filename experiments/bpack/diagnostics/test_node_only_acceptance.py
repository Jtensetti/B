"""Two real npm libraries, nullable output, and a rejected return boundary."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from compare_node_only import dependency_hashes
from node_only import seal
from paired_launch import isolated_env


ROOT = Path(__file__).resolve().parents[3]
ACCEPT = '''use js:"fastest-levenshtein" as words
use js:semver as versions
let query = "Trellebog"
let suggestion = words.closest(query, ["Malmö", "Trelleborg", "Lund"])
print suggestion
print words.distance(query, suggestion)
print versions.valid("v1.2.3") ?? "invalid"
print versions.valid("not a version") ?? "invalid"
'''
BAD_RETURN = '''use js:semver as versions
foreign versions.coerce(Text) -> Text
print versions.coerce("v1.2")
'''


@pytest.mark.parametrize("source,expected", [
    (ACCEPT, ["Trelleborg", "1", "1.2.3", "invalid"]),
    (BAD_RETURN, None),
], ids=["two-packages-and-option", "wrong-foreign-return"])
def test_node_only_matches_hosted_boundary(tmp_path, source, expected):
    modules = Path(os.environ.get(
        "BEE_TEST_NODE_MODULES", ROOT / "experiments" / "node-interop" / "node_modules"
    ))
    if not os.environ.get("BVM") or not modules.is_dir():
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM and the pinned npm packages")
        pytest.skip("Node-only probe needs BVM and the pinned npm packages")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    project.mkdir()
    shutil.copytree(modules, project / "node_modules")
    path = project / "app.bee"
    path.write_text(source, encoding="utf-8")
    hosted, node = tmp_path / "hosted.hive", tmp_path / "node.hive"
    subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", path, "--edition", "0.37",
         "--strict", "--target", "hive", "-o", hosted],
        check=True, timeout=150,
    )
    seal(path, node)
    hosted_files, hosted_python = dependency_hashes(hosted)
    node_files, node_python = dependency_hashes(node)
    assert hosted_files == node_files and hosted_python and not node_python
    assert any("/semver/" in key for key in node_files)
    if expected is not None:
        assert any("/fastest-levenshtein/" in key for key in node_files)
    shutil.rmtree(project)

    for archive in (hosted, node):
        env = isolated_env(tmp_path, tmp_path / archive.stem)
        subprocess.run([engine, "verify", archive], env=env, check=True, timeout=30)
        run = subprocess.run([engine, "run", archive], cwd=tmp_path, env=env,
                             capture_output=True, text=True, timeout=30)
        if expected is None:
            assert run.returncode != 0 and not run.stdout
            diagnostic = ("Export did not return the declared Text value" if archive == hosted
                          else "Expected Text at B boundary")
            assert diagnostic in run.stderr, run.stderr
        else:
            assert (run.returncode, run.stdout.splitlines(), run.stderr) == (0, expected, "")


@pytest.mark.parametrize("name", ["b.toml", "app.bee.api-lock.json"])
def test_rejects_unhandled_project_contracts(tmp_path, name):
    source = tmp_path / "app.bee"
    source.write_text(ACCEPT, encoding="utf-8")
    (tmp_path / name).write_text("", encoding="utf-8")
    output = tmp_path / "app.hive"
    with pytest.raises(ValueError, match="project manifests or checked API locks"):
        seal(source, output)
    assert not output.exists()
