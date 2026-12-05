"""Hive relocation must actually clear its cache before the cold replay."""
import importlib.util
import os
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "bpack_smoke.py"
SPEC = importlib.util.spec_from_file_location("bee_bpack_smoke", SCRIPT)
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


def windows_error(code):
    error = PermissionError("test lock")
    error.winerror = code
    return error


@pytest.mark.parametrize("winerror,failures,expected_attempts", [
    (32, 2, 3),
    (32, 100, 8),
    (5, 1, 1),
    (None, 1, 1),
])
def test_cache_delete_retry_is_bounded(monkeypatch, tmp_path, winerror, failures, expected_attempts):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "node.exe").write_bytes(b"fixture")
    attempts = []
    sleeps = []
    remove = smoke.shutil.rmtree
    error = windows_error(winerror)

    def try_remove(path):
        assert path == cache
        attempts.append(path)
        if len(attempts) <= failures:
            raise error
        remove(path)

    monkeypatch.setattr(smoke.shutil, "rmtree", try_remove)
    monkeypatch.setattr(smoke, "sleep", sleeps.append)
    if failures < expected_attempts:
        smoke.clear_replay_cache(cache)
        assert not cache.exists()
    else:
        with pytest.raises(PermissionError) as failed:
            smoke.clear_replay_cache(cache)
        assert failed.value is error
        assert cache.is_dir()
    assert len(attempts) == expected_attempts
    assert len(sleeps) == expected_attempts - 1
    assert sum(sleeps) < 7


@pytest.mark.skipif(os.name != "nt", reason="Windows denies unlink of an open file")
def test_cache_delete_retries_a_real_windows_lock(monkeypatch, tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    executable = cache / "node.exe"
    executable.write_bytes(b"fixture")
    sleeps = []

    with executable.open("rb") as locked:
        def release(delay):
            sleeps.append(delay)
            locked.close()

        monkeypatch.setattr(smoke, "sleep", release)
        smoke.clear_replay_cache(cache)

    assert sleeps == [0.05]
    assert not cache.exists()


def test_replay_directory_retries_after_the_last_launch(monkeypatch, tmp_path):
    target = tmp_path / "cold-replay"
    target.mkdir()
    monkeypatch.setattr(smoke.tempfile, "mkdtemp", lambda **kwargs: str(target))
    attempts = []
    sleeps = []
    remove = smoke.shutil.rmtree

    def try_remove(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise windows_error(32)
        remove(path)

    monkeypatch.setattr(smoke.shutil, "rmtree", try_remove)
    monkeypatch.setattr(smoke, "sleep", sleeps.append)
    with smoke.replay_directory() as replay:
        assert replay == target
        (replay / "node.exe").write_bytes(b"fixture")
        assert not attempts

    assert attempts == [target, target]
    assert sleeps == [0.05]
    assert not target.exists()
