import os
import sys

import pytest

from paired_launch import PHASES, archive_digest, cold_phases, isolated_env, measure


def test_ready_and_work_timing(tmp_path):
    payload = "print('ready', flush=True); assert input() == 'go'; print('answer')"
    result = measure([sys.executable, "-c", payload], os.environ, tmp_path,
                     b"ready", b"answer", 10)
    assert set(result) == {"startup_ms", "work_ms"} and min(result.values()) > 0


def test_rejects_bad_answers_and_stalled_programs(tmp_path):
    bad = [sys.executable, "-c", "print('ready', flush=True); input(); print('bad')"]
    with pytest.raises(RuntimeError, match="unexpected output"):
        measure(bad, os.environ, tmp_path, b"ready", b"answer", 10)
    stalled = [sys.executable, "-c", "import time; time.sleep(60)"]
    with pytest.raises(RuntimeError):
        measure(stalled, os.environ, tmp_path, b"ready", b"answer", 0.1)

def test_cold_trace_reports_intervals_and_residual():
    log = b"unrelated stderr\n" + b"".join(
        f"BEE_HIVE_TIMING\t{phase}\t{i * 1_000_000}\n".encode()
        for i, phase in enumerate(PHASES, start=1)
    )
    assert cold_phases(log, 12) == {**dict.fromkeys(PHASES, 1), "outside_trace_ms": 4}
    with pytest.raises(RuntimeError, match="complete cold Hive"):
        cold_phases(log.replace(b"cache_plan", b"elsewhere"), 12)
    with pytest.raises(RuntimeError, match="ordering"):
        cold_phases(log, 2)


def test_windows_env_preserves_only_system_paths(tmp_path):
    parent = {"SystemRoot": r"C:\Windows", "PATH": "ambient tools", "PYTHONPATH": "ambient modules"}
    env = isolated_env(tmp_path, tmp_path / "cache", parent)
    assert env["SystemRoot"] == parent["SystemRoot"]
    assert env["PATH"] == env["TEMP"] == env["TMP"] == str(tmp_path)
    assert "PYTHONPATH" not in env


def test_archive_digest_detects_changes(tmp_path):
    archive = tmp_path / "demo.hive"
    archive.write_bytes(b"same size, original")
    initial = archive_digest(archive)
    archive.write_bytes(b"same size, modified")
    assert len(initial) == 64 and initial != archive_digest(archive)
