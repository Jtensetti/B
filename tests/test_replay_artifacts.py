"""Protect the distinction between an export failure and a program failure."""
from pathlib import Path
import hashlib

from scripts import replay_preview_exports as replay


def test_artifact_results_check_build_status_remove_source_and_pin_hive(tmp_path, monkeypatch):
    source = tmp_path / "input.bee"
    source.write_text("invalid input for the fake compiler")
    failure = (1, b"", b"E_VALUE: invalid Int")
    calls = []

    def invoke(*args):
        path = Path(args[-1])
        if "build" in args:
            path.write_bytes(b"delivery")
            if path.suffix == ".comb":
                return failure
            if path.suffix == ".bir":
                path.unlink()
            return 0, b"", b""
        assert not (path.parent / "source.bee").exists()
        if path.suffix == ".hive":
            assert args[1:-1] == ("run", "--expect-sha256", hashlib.sha256(path.read_bytes()).hexdigest())
        calls.append(path.suffix)
        return failure

    monkeypatch.setattr(replay, "run", invoke)
    results = list(replay.artifact_results("bvm", source, None))
    assert [(kind, phase) for kind, phase, _ in results] == [
        ("bir", "build"), ("comb", "build"), ("hive", "run"), ("native", "run")]
    assert calls == [".hive", ".native"]
    assert source.exists()
