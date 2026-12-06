"""Release preflight checks current operation coverage, not saved reporting."""
import json

import pytest

from test_qualification_outcomes import cli


@pytest.mark.parametrize("edition", [None, "0.37", "0.38", "0.39-preview"])
def test_verify_api_can_require_examples_for_each_current_operation(tmp_path, edition):
    flags = ["--edition", edition] if edition else []
    source = tmp_path / "report.bee"
    inputs = tmp_path / "calls.json"
    original = "use py:math as m\nforeign m.sqrt(Float) -> Float\nprint m.sqrt(81.0)\n"
    source.write_text(original, encoding="utf-8")
    inputs.write_text('{"py:math.sqrt": [[0.0], [81.0]]}', encoding="utf-8")
    lock = tmp_path / "approved.json"
    qualified = cli(tmp_path, "qualify", source, "--cases", inputs, "-o", lock, *flags)
    assert qualified.returncode == 0, qualified
    verify = ["verify-api", source, "--lock", lock, *flags]
    passed = cli(tmp_path, *verify, "--require-examples")
    assert (passed.returncode, passed.stdout, passed.stderr) == (0, "Dependency calls verified\n", ""), passed

    source.write_text(original + 'foreign m.fabs(Float) -> Float\nprint m.fabs(-1.0)\n'
                      'print "the application did not need to start"\n', encoding="utf-8")
    saved = json.loads(lock.read_bytes())
    # This still describes the old program; an operator must not trust it.
    assert saved["coverage"] == dict(used=1, qualified=1, without_examples=[])
    before = lock.read_bytes()
    default = cli(tmp_path, *verify)
    assert (default.returncode, default.stdout, default.stderr) == (0, "Dependency calls verified\n", ""), default
    denied = cli(tmp_path, *verify, "--require-examples")
    assert denied.returncode == 1 and not denied.stdout and "E_API_COVERAGE" in denied.stderr, denied
    assert "py:math.fabs" in denied.stderr and "py:math.sqrt" not in denied.stderr, denied
    assert lock.read_bytes() == before

    inputs.write_text('{"py:math.sqrt": [[0.0], [81.0]], "py:math.fabs": [[-1.0], [0.0]]}', encoding="utf-8")
    qualified = cli(tmp_path, "qualify", source, "--cases", inputs, "-o", lock, *flags)
    assert qualified.returncode == 0, qualified
    assert cli(tmp_path, *verify, "--require-examples").returncode == 0

    # Replaying approved outcomes remains mandatory, not just counting examples.
    saved = json.loads(lock.read_bytes())
    saved["operations"]["py:math.fabs"]["calls"][0]["output"] = 2.0
    lock.write_text(json.dumps(saved), encoding="utf-8")
    denied = cli(tmp_path, *verify, "--require-examples")
    assert denied.returncode == 1 and "E_API_BEHAVIOR" in denied.stderr, denied
