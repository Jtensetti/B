"""Nested Preview imports retain their own aliases without re-exporting sibling internals."""
import hashlib
import shutil

from pathlib import Path

from scripts.release_interop import replay
from test_rounding_preview import PREVIEW, frontends, invoke


def test_nested_ordinary_native_imports_keep_units_and_replay_offline(tmp_path, frontends):
    project = tmp_path / "source"
    project.mkdir()
    for i in range(18):
        (project / f"leaf{i}.bee").write_text(
            f"unit parcel{i} = {i + 2} kg\nfn mass() -> Mass = 3 parcel{i}\n",
            encoding="utf-8")
        (project / f"group{i}.bee").write_text(
            f'import "./leaf{i}.bee" as leaf\nfn mass() -> Mass = leaf.mass()\n',
            encoding="utf-8")
    app = project / "app.bee"
    app.write_text("".join(f'import "./group{i}.bee" as g{i}\n' for i in range(18)) +
                   "print (" + " + ".join(f"g{i}.mass()" for i in range(18)) + ") as kg\n",
                   encoding="utf-8")
    expected = f"{3 * sum(range(2, 20))}.0\n"
    builds = []
    for i, compiler in enumerate(frontends):
        got = invoke(compiler, app, "run")
        assert (got.returncode, got.stdout, got.stderr) == (0, expected, ""), got
        pack = tmp_path / f"masses-{i}.hive"
        made = invoke(compiler, app, "build", PREVIEW, "--target", "hive", "-o", pack)
        assert made.returncode == 0, made
        builds.append((pack, hashlib.sha256(pack.read_bytes()).hexdigest()))
    shutil.rmtree(project)
    for pack, pin in builds:
        result = replay(Path(frontends[1][0]), pack, pin, b"")
        assert (result.returncode, result.stdout, result.stderr) == (0, expected.encode(), b""), result
