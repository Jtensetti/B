"""Preserve the release decision if Node staging cleanup hits a Windows lock."""
import errno
from pathlib import Path

import pytest

from b_lang import bpack, bpack_node_only
from b_lang.types import BError


def _sharing_error():
    error = PermissionError(errno.EACCES, "staged Node file is still open")
    error.winerror = 32
    return error


def _stage_fixture(tmp_path, monkeypatch, locked):
    stage = tmp_path / "source-stage"
    payload = stage / "payload"
    payload.mkdir(parents=True)
    (payload / "app").write_bytes(b"fixture")
    attempts = []

    class Workspace:
        name = str(stage)

        def cleanup(self):
            attempts.append(True)
            if locked(len(attempts)):
                raise _sharing_error()

    monkeypatch.setattr(bpack_node_only.tempfile, "TemporaryDirectory", lambda **kwargs: Workspace())
    monkeypatch.setattr(bpack_node_only.time, "sleep", lambda delay: None)
    return attempts


def test_node_stage_cleanup_never_masks_behavior_rejection(tmp_path, monkeypatch):
    attempts = _stage_fixture(tmp_path, monkeypatch, lambda attempt: True)
    previous = tmp_path / "approved.hive"
    previous.write_bytes(b"approved")
    with pytest.raises(BError, match="E_API_BEHAVIOR") as rejection:
        with bpack_node_only._node_workspace():
            raise BError("E_API_BEHAVIOR", "expected 9, observed 8")
    assert len(attempts) == 7
    assert "cleanup also failed" in rejection.value.__notes__[0]
    assert previous.read_bytes() == b"approved"


@pytest.mark.parametrize("permanent", [False, True])
def test_node_stage_cleanup_precedes_replacing_a_hive(tmp_path, monkeypatch, permanent):
    attempts = _stage_fixture(tmp_path, monkeypatch, lambda attempt: permanent or attempt < 3)
    output = tmp_path / "approved.hive"
    output.write_bytes(b"approved")
    target = {"os": "linux", "arch": "amd64", "entry": "app", "args": []}

    def seal():
        with bpack_node_only._node_workspace() as (path, cleanup):
            bpack._archive(path / "payload", output, "0.39-preview", target, [], before_publish=cleanup)

    if permanent:
        with pytest.raises(PermissionError, match="staged Node file is still open"):
            seal()
        assert len(attempts) == 7
        assert output.read_bytes() == b"approved"
    else:
        seal()
        assert len(attempts) == 3
        assert output.read_bytes().startswith(b"PK")
    assert {path.name for path in tmp_path.iterdir()} == {"source-stage", "approved.hive"}
