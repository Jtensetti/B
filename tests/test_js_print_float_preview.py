"""Preserve direct scalar Float output without changing Int or JSON formatting."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_print_float_matches_both_readers_and_exports(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for exported JS")
    source = tmp_path / "invoice.bee"
    model = tmp_path / "model.bee"
    model.write_bytes(Path(__file__).with_name("native_fixtures").joinpath("preview_scaled_module.bee").read_bytes())
    source.write_text(
        'import "./model.bee" as m\n'
        'print m.mass(3) as g\nprint m.mass(1) as kg\nprint m.fee(5 kg)\n'
        'let subtotal: Float = 5.0\nprint subtotal\n'
        'print as_decimal(read_input())\nprint 0.0\nprint 4.25\n'
        'print 0.0001\nprint 0.00001\nprint 0.0000001\nprint 10000000000000000.0\n'
    )
    expected = "12000.0\n4.0\n4\n5.0\n-0.0\n0.0\n4.25\n0.0001\n1e-05\n1e-07\n1e+16\n"
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def check(cmd):
        result = subprocess.run(cmd, input="-0.0", env=env, text=True, capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    for cli in frontends:
        check([*cli, "run", source, "--edition", PREVIEW])
    for target, runtime in (("py", sys.executable), ("js", node)):
        output = tmp_path / f"invoice.{target}"
        built = invoke(frontends[0], source, "build", PREVIEW, "--target", target, "-o", output)
        assert not built.returncode, built
        check([runtime, output])

    source.write_text("print 5.0\nprint -0.0\nprint 0.00001\n")
    old = tmp_path / "previous.cjs"
    built = invoke(frontends[0], source, "build", "0.38", "--target", "js", "-o", old)
    assert not built.returncode, built
    assert subprocess.check_output([node, old], text=True, timeout=30) == "5\n0\n0.00001\n"
