"""A wording edit and a timing drift must produce distinct Bee reports."""
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import native


def test_native_and_hive_check_ordered_webvtt_timestamps():
    if not shutil.which("go") and not shutil.which("bvm"):
        # Keep the ordinary source-only test installation usable.
        import os
        if not os.environ.get("BVM"):
            pytest.skip("install bvm or Go to build the native fixtures")
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, repo / "experiments/subtitle-maintenance/vtt_preservation.py", native.engine()],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "a 1 ms edit was detected" in result.stdout


def test_native_and_hive_track_subtitle_policy_state():
    if not shutil.which("go") and not shutil.which("bvm"):
        import os
        if not os.environ.get("BVM"):
            pytest.skip("install bvm or Go to build the native fixtures")
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, repo / "experiments/subtitle-maintenance/stateful_trial.py", native.engine()],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "agree with the reference" in result.stdout


def test_native_and_hive_start_from_raw_webvtt():
    if not shutil.which("go") and not shutil.which("bvm"):
        import os
        if not os.environ.get("BVM"):
            pytest.skip("install bvm or Go to build the native fixtures")
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, repo / "experiments/subtitle-maintenance/raw_vtt_trial.py", native.engine()],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "five valid and seven rejected inputs agreed" in result.stdout
