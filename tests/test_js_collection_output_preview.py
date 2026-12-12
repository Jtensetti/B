"""Printed values, typed JSON text and compact dynamic JSON are distinct."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_print_collections_and_json_share_checked_types(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for exported JS")
    source = tmp_path / "readings.bee"
    source.write_text(r'''record Sample { values: List[Option[Float]], name: Text }
let row = Sample(values: [1, none, 2.5, as_decimal("-0.0")], name: "Å, \"z\": 🐝")
print [1, 2.5]
print {"a": 1, "b": 2.5}
print (if true then 1 else none) ?? 2.5
print pick_low(10, 12.5)
print [true, false]
print ["a'b", "a\"b", "a\\b", "line\nbreak", "🐝"]
print write_typed_json(row)
print write_typed_json([[false, true], []])
let value = read_json("[2,3]")
print write_json(value)
print value
''', encoding="utf-8")
    expected = r'''[1.0, 2.5]
{'a': 1.0, 'b': 2.5}
1.0
10.0
[True, False]
["a'b", 'a"b', 'a\\b', 'line\nbreak', '🐝']
{"values": [1.0, null, 2.5, -0.0], "name": "Å, \"z\": 🐝"}
[[false, true], []]
[2,3]
[2, 3]
'''
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    for cmd in frontends:
        run = invoke(cmd, source, "run", PREVIEW)
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
    for target, runtime in (("py", sys.executable), ("js", node)):
        output = tmp_path / f"readings.{target}"
        built = invoke(frontends[0], source, "build", PREVIEW, "--target", target, "-o", output)
        assert not built.returncode, built
        run = subprocess.run([runtime, output], capture_output=True, encoding="utf-8", timeout=30, env=env)
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run

    source.write_text("print [true, false]\nprint write_typed_json([1, 2])\n")
    output = tmp_path / "old.cjs"
    built = invoke(frontends[0], source, "build", "0.38", "--target", "js", "-o", output)
    assert not built.returncode, built
    assert subprocess.check_output([node, output], text=True, timeout=30) == "[true,false]\n[1,2]\n"


def test_preview_js_keeps_binary_tail_after_line_reads(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for exported JS")
    source = tmp_path / "input.bee"
    output = tmp_path / "input.cjs"
    source.write_text("print next_line()\nprint next_line()\nprint write_typed_json(read_bytes())\nprint next_line()\n")
    header = b"a" * 8191 + "🐝".encode()
    data = header + b"\r\nsecond\n\x00\xff\xfe\n"
    expected = header + b"\nsecond\n[0, 255, 254, 10]\n\n"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", output)
    assert not built.returncode, built
    for cmd in ([*frontends[0], "run", source, "--edition", PREVIEW],
                [*frontends[1], "run", source, "--edition", PREVIEW], [node, output]):
        result = subprocess.run(cmd, input=data, capture_output=True, timeout=30)
        assert result.returncode == 0 and not result.stderr, result
        assert result.stdout.replace(b"\r\n", b"\n") == expected
    source.write_text("print next_line()\nprint read_input()\nprint next_line()\n")
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", output)
    assert not built.returncode, built
    assert subprocess.check_output([node, output], input=b"head\nx\r\ny\rend") == b"head\nx\ny\nend\n\n"
    assert subprocess.check_output([node, output], input=b"unterminated") == b"unterminated\n\n\n"


def test_js_dynamic_record_selection_preserves_the_original_numeric_type(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for exported JS")
    source = tmp_path / "fields.bee"
    output = tmp_path / "fields.cjs"
    source.write_text('''let entries = {tea = {value = 1, prices = [1]}, ink = {value = 2.0, prices = [2.0]}}
let entry = entries[read_input()] ?? {value = 0.0, prices = [0.0]}
let raw = entry.value
let bound = let v: Float = entry.value in v
print raw
print bound
print write_typed_json(entry.prices)
''')
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "js", "-o", output)
    assert not built.returncode, built
    for cmd in ([*frontends[0], "run", source, "--edition", PREVIEW],
                [*frontends[1], "run", source, "--edition", PREVIEW], [node, output]):
        for key, expected in (("tea", "1\n1.0\n[1]\n"), ("ink", "2.0\n2.0\n[2.0]\n"),
                              ("absent", "0.0\n0.0\n[0.0]\n")):
            result = subprocess.run(cmd, input=key, text=True, capture_output=True, timeout=30)
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
