import os
import sys

import pytest

from paired_launch import measure

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX diagnostic")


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
