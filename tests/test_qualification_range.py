import json
import os
import subprocess
import sys

import pytest

from b_lang.qualification import expand_inputs
from b_lang.types import BError


@pytest.mark.parametrize("bounds", [[1, 0], [1, 10001], [True, 1], [1.5, 2], [1]])
def test_invalid_integer_domain(bounds):
    with pytest.raises(BError, match="int_range"):
        expand_inputs("py:rates.fee", {"int_range": bounds})


def test_complete_integer_domain_preserves_original_calls(tmp_path):
    provider = tmp_path / "rates.py"
    provider.write_text("def fee(v: int) -> int:\n    return min(v, 5)\n")
    (tmp_path / "rates.pyi").write_text("def fee(v: int) -> int: ...\n")
    source = tmp_path / "app.bee"
    source.write_text("use py:rates as r\nprint r.fee(2)\n")
    (tmp_path / "inputs.json").write_text('{"py:rates.fee":{"int_range":[-2,7]}}')
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    cli = [sys.executable, "-m", "b_lang.cli"]
    record = subprocess.run([*cli, "qualify", source, "--cases", "inputs.json"],
                            cwd=tmp_path, env=env, capture_output=True, text=True)
    assert record.returncode == 0, record.stderr
    lock = tmp_path / "app.bee.api-lock.json"
    original = lock.read_bytes()
    calls = json.loads(original)["operations"]["py:rates.fee"]["calls"]
    assert calls == [{"args": [n], "output": min(n, 5)} for n in range(-2, 8)]
    provider.write_text("def fee(v: int) -> int:\n    return min(v, 6)\n")
    check = subprocess.run([*cli, "check", source, "--strict"], cwd=tmp_path, env=env,
                           capture_output=True, text=True)
    assert check.returncode and "E_API_BEHAVIOR: py:rates.fee on [6]" in check.stderr
    assert lock.read_bytes() == original and check.stdout == ""
