"""A dependency lock records errors as behavior and names the locked operation for every interface change."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
MAIN = """use py:fees as fees
foreign fees.rate(Int) -> Int
foreign fees.label(Text) -> Text
print fees.rate(3)
print fees.label("a")
"""
BASE = """def rate(n: int) -> int:
    if n < 0:
        raise ValueError("negative")
    return n * 10

def label(s: str) -> str:
    return s.upper()
"""


def cli(project, *args):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-P", "-m", "b_lang.cli", *args], cwd=project, env=env,
                          capture_output=True, text=True, timeout=120)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "main.bee").write_text(MAIN)
    (tmp_path / "fees.py").write_text(BASE)
    (tmp_path / "inputs.json").write_text('{"py:fees.rate":[[-1],[0],[3]],"py:fees.label":[["a"]]}')
    done = cli(tmp_path, "qualify", "main.bee", "--cases", "inputs.json")
    assert done.returncode == 0, done.stderr
    return tmp_path


@pytest.mark.parametrize("candidate, diagnostic", [
    (BASE.replace('raise ValueError("negative")', 'raise ValueError("n must be at least 0")'), None),
    (BASE.replace("n * 10", "10 * n"), None),
    (BASE.replace("def rate(n: int)", "def rate(n: int, scale: int = 1)"), None),
    (BASE.replace('        raise ValueError("negative")\n', "        pass\n"),
     "E_API_BEHAVIOR: py:fees.rate on [-1]: expected error ValueError, observed -10"),
    (BASE.replace("ValueError", "KeyError"),
     "E_API_BEHAVIOR: py:fees.rate on [-1]: expected error ValueError, observed error KeyError"),
    (BASE.replace("return n * 10", "if n == 3:\n        raise RuntimeError('three')\n    return n * 10"),
     "E_API_OBSERVATION: py:fees.rate on [3]: three"),
    (BASE.split("def label")[0], "E_API_SIGNATURE: py:fees.label: the library no longer defines label"),
    (BASE.replace("def rate(n: int)", "def rate(n: int, scale: int)"), "E_API_SIGNATURE: py:fees.rate: the library interface changed"),
    (BASE.replace("def label(s: str) -> str", "def label(s: str) -> int"), "E_API_SIGNATURE: py:fees.label: the library interface changed"),
])
def test_candidate_outcomes(project, candidate, diagnostic):
    (project / "fees.py").write_text(candidate)
    done = cli(project, "check", "main.bee", "--strict")
    if diagnostic is None:
        assert done.returncode == 0, done.stderr
    else:
        assert done.returncode == 1
        assert ("B check: " + diagnostic) in done.stderr


def test_a_call_that_does_not_return_is_reported(project, monkeypatch):
    (project / "fees.py").write_text(BASE.replace("return n * 10", "while n == 3:\n        pass\n    return n * 10"))
    env_seconds = "2"
    done = subprocess.run(
        [sys.executable, "-P", "-c",
         "import sys; from b_lang import qualification as q; q.CALL_SECONDS = float(sys.argv[1]);"
         "from b_lang.cli import main; sys.exit(main(['check', 'main.bee', '--strict']))", env_seconds],
        cwd=project, env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1
    assert "E_API_OBSERVATION: py:fees.rate on [3]: did not return within 2.0 s" in done.stderr


def test_grid_domain_covers_every_combination(tmp_path):
    (tmp_path / "main.bee").write_text("use py:fees as fees\nforeign fees.cap(Int, Int) -> Int\nprint fees.cap(3, 4)\n")
    (tmp_path / "fees.py").write_text("def cap(a: int, b: int) -> int:\n    return min(a * b, 50)\n")
    (tmp_path / "inputs.json").write_text('{"py:fees.cap":{"grid":[[0,5,9],[1,6,11]]}}')
    assert cli(tmp_path, "qualify", "main.bee", "--cases", "inputs.json").returncode == 0
    (tmp_path / "fees.py").write_text("def cap(a: int, b: int) -> int:\n    return min(a * b, 60)\n")
    done = cli(tmp_path, "check", "main.bee", "--strict")
    assert "E_API_BEHAVIOR: py:fees.cap on [5,11]: expected 50, observed 55" in done.stderr


def test_frozen_edition_keeps_provider_output_separate_from_api_diagnostics(tmp_path):
    from b_lang.qualification import for_edition
    from b_lang.types import BError

    program = tmp_path / "main.bee"
    program.write_text("use py:metering as m\nforeign m.rounded(Int) -> Int\nprint m.rounded(3)\n")
    provider = tmp_path / "metering.py"
    source = "def rounded(n: int) -> int:\n    print('meter reading')\n    return n + 4\n"
    provider.write_text(source)
    lock = for_edition(program, {"py:metering.rounded": [[3]]}, "0.37")
    assert for_edition(program, lock, "0.37", verify=True)["edition"] == "0.37"
    provider.write_text(source.replace("n + 4", "n + 14"))
    with pytest.raises(BError) as failure:
        for_edition(program, lock, "0.37", verify=True)
    assert failure.value.code == "E_API_BEHAVIOR"
    assert failure.value.message == "py:metering.rounded on [3]: expected 7, observed 17"
