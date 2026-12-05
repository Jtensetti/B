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


@pytest.mark.parametrize("word", ["pick_low", "pick_high"])
@pytest.mark.parametrize("definitions, args", [
    ("record Invoice { cents: Int }\n", "Invoice(20), Invoice(35)"),
    ('let width: Any = read_json("20")\n', "width, 35"),
    ("", "none, none"),
])
def test_preview_rejects_an_unorderable_pair_before_artifact_creation(tmp_path, frontends, word, definitions, args):
    source = tmp_path / "not-orderable.bee"
    binary = tmp_path / "kept.hive"
    binary.write_bytes(b"prior output")
    source.write_text(f"{definitions}print {word}({args})\n", encoding="utf-8")
    for cmd in frontends:
        issue = invoke(cmd, source, "check")
        assert issue.returncode == 1 and "E_TYPE:" in issue.stderr, issue
        build = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", binary)
        assert build.returncode == 1 and "E_TYPE:" in build.stderr, build
        assert binary.read_bytes() == b"prior output"


def test_preview_still_orders_known_pairs_and_preserves_frozen_decision(tmp_path, frontends):
    source = tmp_path / "pairs.bee"
    source.write_text(
        "print pick_low(10, 12.5)\n"
        'print pick_high("b", "a")\n'
        "print pick_high([false, true], [true])\n",
        encoding="utf-8",
    )
    for cmd in frontends:
        out = invoke(cmd, source, "run")
        assert (out.returncode, out.stdout, out.stderr) == (0, "10.0\nb\n[True]\n", ""), out
    source.write_text("record Invoice { cents: Int }\nprint pick_low(Invoice(20), Invoice(35))\n")
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode == 0, frozen
    run = invoke(frontends[1], source, "run", "0.38")
    assert run.returncode == 1 and "cannot be ordered" in run.stderr, run


@pytest.mark.parametrize(("definitions", "relation"), [
    ('let earlier = {"cents": 10}\nlet later = {"cents": 20}\n', "earlier < later"),
    ("record Invoice { cents: Int }\nlet earlier = Invoice(10)\nlet later = Invoice(20)\n", "earlier <= later"),
    ("record Invoice { cents: Int }\nlet earlier = [[Invoice(10)]]\nlet later = [[Invoice(20)]]\n", "later > earlier"),
    ("", "none >= none"),
])
def test_preview_rejects_relational_operators_on_unorderable_types(
    tmp_path, frontends, definitions, relation
):
    source = tmp_path / "invoices.bee"
    source.write_text(f"{definitions}print {relation}\n", encoding="utf-8")
    archive = tmp_path / "approved.hive"
    archive.write_bytes(b"approved snapshot")
    for cmd in frontends:
        rejected = invoke(cmd, source, "check")
        assert rejected.returncode == 1 and "E_TYPE:" in rejected.stderr, rejected
        rejected = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert rejected.returncode == 1 and "E_TYPE:" in rejected.stderr, rejected
        assert archive.read_bytes() == b"approved snapshot"
    # This edition still accepts the same standalone source as before.
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode == 0, frozen


def test_preview_orders_values_but_keeps_structural_equality(tmp_path, frontends):
    source = tmp_path / "invoice-comparison.bee"
    source.write_text(
        "record Invoice { cents: Int }\n"
        "print Invoice(10) != Invoice(20)\n"
        'print {"cents": 10} == {"cents": 10}\n'
        "print [Invoice(10)] == [Invoice(10)]\n"
        "print none == none\n"
        "print [[false]] < [[true]]\n"
        "print 9007199254740993 > 9007199254740992\n"
        "print 10 <= 10.5\n"
        'print "faktura" < "kvitto"\n',
        encoding="utf-8",
    )
    expected = "True\n" * 8
    archives = []
    for i, cmd in enumerate(frontends):
        actual = invoke(cmd, source, "run")
        assert (actual.returncode, actual.stdout, actual.stderr) == (0, expected, ""), actual
        archive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    for archive in archives:
        actual = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30)
        assert (actual.returncode, actual.stdout, actual.stderr) == (0, expected, ""), actual
