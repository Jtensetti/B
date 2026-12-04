"""Both preview frontends order Bool lists with the existing comparator."""
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_orders_nested_boolean_lists(tmp_path, frontends):
    source = tmp_path / "decisions.bee"
    source.write_text(
        "let flags: List[Bool] = [true, false, true]\n"
        "let lists: List[List[Bool]] = [[true], [false, true], [false], [], [true, false]]\n"
        "print write_typed_json(line_up(flags))\n"
        "print pick_low(flags)\n"
        "print pick_high(flags)\n"
        "print write_typed_json(line_up(lists))\n"
        "print write_typed_json(pick_low(lists))\n"
        "print write_typed_json(pick_high(lists))\n",
        encoding="utf-8",
    )
    expected = "[false, true, true]\nFalse\nTrue\n[[], [false], [false, true], [true], [true, false]]\n[]\n[true, false]\n"
    archives = []
    for i, cmd in enumerate(frontends):
        checked = invoke(cmd, source, "check", PREVIEW)
        assert checked.returncode == 0, checked
        direct = invoke(cmd, source, "run", PREVIEW)
        assert (direct.returncode, direct.stdout, direct.stderr) == (0, expected, ""), direct
        archive = tmp_path / f"decisions-{i}.hive"
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 0, built
        archives.append(archive)
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode == 1 and "cannot sort List[Bool]" in frozen.stderr
    source.unlink()
    for archive in archives:
        replay = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30)
        assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


@pytest.mark.parametrize("word", ["line_up", "pick_low", "pick_high"])
def test_preview_still_rejects_ordering_records(tmp_path, frontends, word):
    source = tmp_path / "unordered.bee"
    source.write_text(
        "record State { ready: Bool }\n" f"print {word}([State(true), State(false)])\n",
        encoding="utf-8",
    )
    for cmd in frontends:
        result = invoke(cmd, source, "check")
        assert result.returncode == 1 and "E_TYPE:" in result.stderr, result
