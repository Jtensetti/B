import subprocess
import sys

import pytest

from run import process_sample, source, verify


def test_signature_variant_changes_only_the_shared_function():
    clean = source("valid", 4).splitlines()
    broken = source("shared-signature", 4).splitlines()
    assert clean[1:] == broken[1:]
    assert clean[0] == "fn shared(value: Int) -> Int = value + 1"
    assert broken[0] == "fn shared(value: Text) -> Int = 0"
    assert sum("= shared(value)" in line for line in clean) == 4


@pytest.mark.parametrize("case,line", [("one-early", 3), ("one-late", 6)])
def test_single_error_controls_have_one_known_bad_call(case, line):
    calls = [i for i, text in enumerate(source(case, 4).splitlines(), 1)
             if "= shared(value)" in text]
    assert calls == [line]


def test_wrong_category_and_unexpected_acceptance_are_not_timed_as_success():
    with pytest.raises(RuntimeError, match="wrong diagnostic"):
        verify("reference", "one-early",
               subprocess.CompletedProcess([], 1, stderr="E_PARSE: bad grammar"))
    with pytest.raises(RuntimeError, match="wrong diagnostic"):
        verify("standalone", "one-late", subprocess.CompletedProcess([], 0, stderr=""))


@pytest.mark.skipif(sys.platform != "linux", reason="Linux wait4 resource accounting")
def test_observer_records_process_exit_and_times_out(tmp_path):
    result, sample = process_sample(
        [sys.executable, "-c", "import sys; sys.stderr.write('checked'); sys.exit(1)"], tmp_path)
    assert (result.returncode, result.stderr) == (1, "checked")
    assert sample["wall_ms"] > 0 and sample["peak_process_rss_kib"] > 0
    with pytest.raises(subprocess.TimeoutExpired):
        process_sample([sys.executable, "-c", "import time; time.sleep(10)"], tmp_path, timeout=0.1)
