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


def test_measure_two_markers(tmp_path):
    payload = "print('before', flush=True); print('ready', flush=True); input(); print('answer')"
    result = measure([sys.executable, "-c", payload], os.environ, tmp_path,
                     b"ready", b"answer", 10, before_call=b"before")
    assert result["to_pre_call_ms"] > 0
    assert result["pre_call_to_ready_ms"] >= 0
    assert result["startup_ms"] == pytest.approx(
        result["to_pre_call_ms"] + result["pre_call_to_ready_ms"]
    )
    with pytest.raises(RuntimeError, match="Unexpected pre-call marker"):
        measure([sys.executable, "-c", payload], os.environ, tmp_path,
                b"ready", b"answer", 10, before_call=b"missing")


def test_windows_trace_includes_successful_start():
    phases = (*PHASES, "child_started")
    log = b"".join(
        f"BEE_HIVE_TIMING\t{phase}\t{i * 1_000_000}\n".encode()
        for i, phase in enumerate(phases, start=1)
    )
    assert cold_phases(log, 12, child_started=True) == {
        **dict.fromkeys(phases, 1), "outside_trace_ms": 3,
    }


def test_instrument_only_the_first_semver_call(tmp_path):
    from pathlib import Path
    from instrument_npm import instrument

    original = Path(__file__).resolve().parents[2] / "bpack-series8" / "fixtures" / "npm.bee"
    source = original.read_text(encoding="utf-8")
    copy = tmp_path / "npm.bee"
    copy.write_text(source, encoding="utf-8")
    instrument(copy)
    marker = 'let starting = signal.ready("npm-before-call")\n'
    actual = copy.read_text(encoding="utf-8")
    assert actual.replace(marker, "") == source
    assert actual.index(marker) < actual.index("let initialized = compatible(0)")
    with pytest.raises(ValueError, match="uninst"):
        instrument(copy)


def test_fresh_direct_counts_preparation_and_uses_distinct_cache(tmp_path, monkeypatch):
    from argparse import Namespace
    from pathlib import Path
    import paired_launch as probe

    hive = tmp_path / "test.hive"
    hive.write_bytes(b"fixture")
    prepared, cold = [], []

    def prepare(engine, hive, target, env, cwd, timeout):
        prepared.append(env["BPACK_CACHE"])
        return (["direct"], env), 70

    def observe(command, env, *args, **kwargs):
        if command[0] == "direct":
            return {"startup_ms": 35, "work_ms": 1}
        if Path(env["BPACK_CACHE"]).name.startswith("cold-"):
            cold.append(env["BPACK_CACHE"])
        return {"startup_ms": 140, "work_ms": 1}

    monkeypatch.setattr(probe, "inspect_target", lambda *args: {})
    monkeypatch.setattr(probe, "native_command", prepare)
    monkeypatch.setattr(probe, "measure", observe)
    result = probe.compare(Namespace(
        engine=tmp_path / "bvm", hive=hive, timeout=2, seed=3, cold=2, pairs=2,
        ready="ready", expected="2135", before_call=None, cold_phases=False, fresh_direct=True,
    ))
    assert [Path(path).name for path in prepared] == ["warm", "prep-0", "prep-1"]
    assert [Path(path).name for path in cold] == ["cold-0", "cold-1"]
    assert result["medians"]["fresh_direct"]["prepare_plus_startup_ms"] == 105
    assert result["medians"]["cold_minus_fresh_total_ms"] == 35


def test_node_only_split_cold_completion_keeps_wait_residual_separate():
    from compare_node_only import split_cold_completion

    def trace(phases):
        return b"".join(f"BEE_HIVE_TIMING\t{phase}\t{i * 1_000_000}\n".encode()
                        for i, phase in enumerate(phases, start=1))

    for windows in (False, True):
        marks = (*PHASES, "child_started") if windows else PHASES
        report = split_cold_completion(trace(marks), 12, windows=windows)
        assert report == {
            "archive_and_manifest_ms": 2, "cache_materialization_ms": 4,
            "payload_extraction_ms": 1, "launch_through_handoff_ms": 2,
            "windows_process_start_ms": 1 if windows else None,
            "outside_engine_trace_ms": 3 if windows else 4,
        }
    with pytest.raises(RuntimeError, match="Unexpected program stderr"):
        split_cold_completion(trace(PHASES) + b"bad stderr\n", 12, windows=False)
