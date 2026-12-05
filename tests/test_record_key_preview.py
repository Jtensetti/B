"""Known bracket keys in a mixed-field record retain their exact field type."""
import json
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


SETUP = '''let invoice = {amount = 9007199254740993, status = "settled", paid = true}
'''


def test_preview_static_record_keys_agree_and_replay_from_hive(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text(SETUP + '''
let column: Text = "amount"
let cents: Int = invoice[column] ?? 0
let state: Text = invoice["status"] ?? "unknown"
let paid: Bool = invoice["paid"] ?? false
print write_typed_json({amount = cents, status = state, paid = paid})
''', encoding="utf-8")
    expected = {"amount": 9007199254740993, "status": "settled", "paid": True}
    archives = []
    for i, frontend in enumerate(frontends):
        rc = invoke(frontend, source, "run")
        assert rc.returncode == 0 and not rc.stderr and json.loads(rc.stdout) == expected, rc
        archive = tmp_path / f"invoice-{i}.hive"
        rc = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert rc.returncode == 0, rc
        archives.append(archive)
    # The historic compiler disagreement is deliberately preserved.
    assert invoke(frontends[0], source, "check", "0.38").returncode == 0
    rc = invoke(frontends[1], source, "check", "0.38")
    assert rc.returncode == 1 and "E_TYPE" in rc.stderr, rc
    source.unlink()
    for archive in archives:
        rc = subprocess.run([*frontends[1], "run", archive], capture_output=True, text=True, timeout=30)
        assert rc.returncode == 0 and not rc.stderr and json.loads(rc.stdout) == expected, rc


@pytest.mark.parametrize("expr", [
    'let bad: Int = invoice["status"] ?? 0',
    'let bad: Bool = invoice["amount"] ?? false',
    'let bad: Text = invoice["paid"] ?? "unknown"',
])
def test_preview_cannot_borrow_the_type_of_another_record_field(tmp_path, frontends, expr):
    source = tmp_path / "invalid.bee"
    source.write_text(SETUP + expr + "\n", encoding="utf-8")
    delivery = tmp_path / "approved.hive"
    delivery.write_bytes(b"approved package")
    for frontend in frontends:
        rc = invoke(frontend, source, "check")
        assert rc.returncode == 1 and "E_TYPE" in rc.stderr, rc
        rc = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", delivery)
        assert rc.returncode == 1 and "E_TYPE" in rc.stderr, rc
        assert delivery.read_bytes() == b"approved package"

def test_preview_does_not_assume_shadowed_key_is_the_global_constant(tmp_path, frontends):
    source = tmp_path / "shadowed.bee"
    source.write_text(SETUP + """
let column: Text = "amount"
let selected: Int = let column: Text = read_input() in invoice[column] ?? 0
print selected
""", encoding="utf-8")
    checked = invoke(frontends[1], source, "check")
    assert checked.returncode == 1 and "E_TYPE" in checked.stderr, checked
