"""Preview total must keep the same numeric meaning on all Python versions."""
import os
from pathlib import Path
import subprocess
import sys

from b_lang._preview_total import preview_total
from b_lang.editions import host_reader
from test_rounding_preview import PREVIEW, frontends, invoke


def test_total_keeps_integer_prefix_and_compensates_after_conversion():
    n = 2 ** 80
    assert type(preview_total([])) is int
    assert preview_total([n, 1, -n]) == 1
    assert preview_total([n, 1, -n, 0.5]) == 1.5
    assert preview_total([1.0, 1e16, -1e16]) == 1.0
    assert preview_total([1e16, 1.0, -1e16]) == 1.0
    assert type(preview_total([1.0, -1])) is float


def test_total_compensates_dynamic_input(tmp_path, frontends):
    src = tmp_path / "read.bee"
    src.write_text("""let a = as_decimal(next_line())
print total([a, 10000000000000000.0, -10000000000000000.0])
print total([10000000000000000.0, a, -10000000000000000.0])
""")
    exported = tmp_path / "read.py"
    build = invoke(frontends[0], src, "build", PREVIEW, "--target", "py", "-o", exported)
    assert (build.returncode, build.stderr) == (0, ""), build
    commands = [[*cli, "run", src, "--edition", PREVIEW] for cli in frontends]
    commands.append([sys.executable, exported])
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    for cmd in commands:
        run = subprocess.run(cmd, capture_output=True, input="1.25\n", text=True, timeout=30, env=env)
        assert (run.returncode, run.stdout, run.stderr) == (0, "1.25\n1.25\n", ""), run


def test_previous_reader_retains_its_binding():
    with host_reader("0.38") as root:
        assert 'ast.alias(name="sum", asname="_b_sum")' in (root / "b_lang/lowering.py").read_text(encoding="utf-8")
        assert not (root / "b_lang/_preview_total.py").exists()
