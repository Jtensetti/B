"""A Boolean check stays inside the branch that executes it."""
import os
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


@pytest.mark.parametrize("expression", [
    "if incoming then 1 else 2",
    "not incoming",
    "incoming and true",
    "false or incoming",
])
def test_bad_untyped_boolean_is_a_type_error(tmp_path, frontends, expression):
    source = tmp_path / "condition.bee"
    source.write_text(r'let incoming: Any = read_json("\"fel\"")' + "\nprint " + expression + "\n")
    for frontend in frontends:
        run = invoke(frontend, source, "run")
        assert run.returncode == 1 and not run.stdout and "expected bool" in run.stderr.lower(), run
        assert "interface conversion" not in run.stderr
    historical = invoke(frontends[1], source, "run", "0.38")
    assert historical.returncode == 1 and not historical.stdout and historical.stderr.startswith("E_BIR:"), historical


def test_preview_boolean_guard_preserves_short_circuit_in_sealed_hive(tmp_path, frontends):
    source = tmp_path / "report.bee"
    source.write_text('''
let incoming: Any = read_json(read_input())
let bad: Any = read_json("123")
print if incoming then 17 else 36
print write_typed_json(not incoming)
print write_typed_json(false and bad)
print write_typed_json(true or bad)
''')
    cases = (("true", "17\nfalse\nfalse\ntrue\n"), ("false", "36\ntrue\nfalse\ntrue\n"))
    archives = []
    for i, frontend in enumerate(frontends):
        for payload, expected in cases:
            result = subprocess.run([*frontend, "run", source, "--edition", PREVIEW], input=payload,
                                    capture_output=True, text=True, timeout=30)
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        archive = tmp_path / f"report-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        for payload, expected in cases:
            replay = subprocess.run([*frontends[1], "run", archive], input=payload, cwd=tmp_path,
                                    env=clean, capture_output=True, text=True, timeout=30)
            assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay
        rejected = subprocess.run([*frontends[1], "run", archive], input="123", cwd=tmp_path,
                                  env=clean, capture_output=True, text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and "expected bool" in rejected.stderr.lower()
