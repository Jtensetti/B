"""A named record means the same thing on both 0.39 preview frontends."""
import subprocess
from pathlib import Path

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_record_constructor_replays_typed_fields_and_order(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text(
        """record Invoice { number: Int, tags: List[Text], paid: Float, fee: Option[Float] }
record Reads { first: Text, second: Text }
let number = 9007199254740993
let invoice = Invoice(fee: 7, tags: read_json("[]"), number, paid: 25)
let read = Reads(second: read_input(), first: read_input())
print write_typed_json(invoice)
print invoice.paid
print invoice.fee ?? 0.0
print write_typed_json(read)
""",
        encoding="utf-8",
    )
    expected = (
        '{"number": 9007199254740993, "tags": [], "paid": 25.0, "fee": 7.0}\n'
        '25.0\n7.0\n'
        '{"first": "from recipient\\n", "second": ""}\n'
    )

    def assert_run(command, path, *flags, cwd=None, env=None):
        result = subprocess.run([*command, "run", path, *flags], input="from recipient\n",
                                capture_output=True, text=True, timeout=30, cwd=cwd, env=env)
        assert not result.returncode and not result.stderr and result.stdout == expected, result

    archives = []
    for i, command in enumerate(frontends):
        checked = invoke(command, source, "check")
        assert checked.returncode == 0, checked
        assert_run(command, source, "--edition", PREVIEW)
        archive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(command, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    receiver = tmp_path / "only-hives"
    receiver.mkdir()
    import os
    env = {"PATH": "", "HOME": str(receiver), "BPACK_CACHE": str(receiver / "cache")}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(receiver), TMP=str(receiver))
    for archive in archives:
        moved = archive.rename(receiver / archive.name)
        assert_run(frontends[1], moved, cwd=receiver, env=env)


@pytest.mark.parametrize(("expression", "code"), [
    ('Invoice(1)', "E_ARITY"),
    ('Invoice(number: 1)', "E_ARITY"),
    ('Invoice(number: 1, num: none)', "E_NAME"),
    ('Invoice(number: 1, number: 2)', "E_NAME"),
    ('Invoice(1, note: none)', "E_TYPE"),
    ('Invoice(number: "x", note: none)', "E_TYPE"),
])
def test_preview_rejects_invalid_record_before_replacing_hive(tmp_path, frontends, expression, code):
    source = tmp_path / "invoice.bee"
    source.write_text(f"record Invoice {{ number: Int, note: Option[Text] }}\nlet row = {expression}\n",
                      encoding="utf-8")
    keep = tmp_path / "delivery.hive"
    keep.write_bytes(b"existing delivery")
    for command in frontends:
        invalid = invoke(command, source, "check")
        assert invalid.returncode != 0 and code in invalid.stderr, invalid
        blocked = invoke(command, source, "build", PREVIEW, "--target", "hive", "-o", keep)
        assert blocked.returncode != 0 and code in blocked.stderr, blocked
        assert keep.read_bytes() == b"existing delivery"


def test_preview_arity_does_not_change_frozen_native_constructor(frontends):
    # This fixture deliberately tests a frozen divergence, not current
    # source parity. Check both historical behaviors explicitly.
    source = Path(__file__).parent / "native_fixtures/editions/record-missing-option-038.bee"
    historical_reference = invoke(frontends[0], source, "run", "0.38")
    assert historical_reference.returncode == 1 and "E_ARITY" in historical_reference.stderr
    historical_native = invoke(frontends[1], source, "run", "0.38")
    assert historical_native.returncode == 0 and historical_native.stdout == "none\n"
    for command in frontends:
        current = invoke(command, source, "check")
        assert current.returncode == 1 and "E_ARITY" in current.stderr
