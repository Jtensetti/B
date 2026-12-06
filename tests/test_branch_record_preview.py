"""Both compilers keep one checked record shape across a Preview decision."""
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


SETUP = '''let current = {detail = {cents = 17, label = "current"}, fees = [1]}
let previous = {fees = [2.5], detail = {label = none, cents = 2.5}}
let choose = read_input() == "current"
'''
CONDITIONAL = 'let selected = if choose then current else previous\n'
MATCH = '''enum EntrySource { Current, Previous }
let branch = if choose then EntrySource.Current else EntrySource.Previous
let selected = match branch { EntrySource.Current => current, EntrySource.Previous => previous }
'''


@pytest.mark.parametrize("decision", [CONDITIONAL, MATCH])
def test_preview_decision_joins_records_and_widens_before_untyped_reads(tmp_path, frontends, decision):
    source = tmp_path / "report.bee"
    body = ('print write_typed_json(selected)\n'
            'print selected.detail.cents\n'
            'print selected.detail.label ?? "unlabeled"\n'
            'print current.detail.cents\n')
    expected = {
        "current": '{"detail": {"cents": 17.0, "label": "current"}, "fees": [1.0]}\n17.0\ncurrent\n17\n',
        "previous": '{"detail": {"cents": 2.5, "label": null}, "fees": [2.5]}\n2.5\nunlabeled\n17\n',
    }

    def check_run(command):
        for key, stdout in expected.items():
            ret = subprocess.run(command, input=key, text=True, capture_output=True, timeout=30)
            assert (ret.returncode, ret.stdout, ret.stderr) == (0, stdout, ""), ret

    archives = []
    for i, front in enumerate(frontends):
        source.write_text(SETUP + decision + body, encoding="utf-8")
        check_run([*front, "run", source, "--edition", PREVIEW])
        output = tmp_path / f"report-{i}.hive"
        built = invoke(front, source, "build", PREVIEW, "--target", "hive", "-o", output)
        assert built.returncode == 0, built
        approved = output.read_bytes()
        archives.append(output)
        invalid = SETUP.replace("cents = 2.5", 'cents = "wrong"')
        source.write_text(invalid + decision + body, encoding="utf-8")
        stopped = invoke(front, source, "build", PREVIEW, "--target", "hive", "-o", output)
        assert stopped.returncode == 1 and "E_TYPE" in stopped.stderr, stopped
        assert output.read_bytes() == approved
    source.unlink()
    for path in archives:
        check_run([*frontends[1], "run", path])
