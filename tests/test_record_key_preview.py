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
    # A runtime key is supported, but must never acquire the global
    # constant's type: the actual choice is checked at the Int boundary.
    for frontend in frontends:
        rejected = subprocess.run([*frontend, "run", source, "--edition", PREVIEW], input="status",
                                  capture_output=True, text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and "expected int" in rejected.stderr.lower(), rejected
        for key, expected in (("amount", "9007199254740993\n"), ("missing", "0\n")):
            accepted = subprocess.run([*frontend, "run", source, "--edition", PREVIEW], input=key,
                                      capture_output=True, text=True, timeout=30)
            assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, expected, ""), accepted


def test_preview_runtime_key_retains_shared_nested_record_type(tmp_path, frontends):
    text = (
        'let ledger = {current = {cents = 9007199254740993, label = "current"}, '
        'previous = {label = none, cents = 23}}\n'
        'let column: Text = read_input()\n'
        'let invoice = ledger[column] ?? {cents = 0, label = "missing"}\n'
    )
    source = tmp_path / "nested.bee"
    invoice = ('let amount: Int = invoice.cents\n'
               'let label: Text = invoice.label ?? "unlabeled"\n'
               'print write_typed_json({amount = amount, label = label})\n')
    confirmed = {
        "current": {"amount": 9007199254740993, "label": "current"},
        "previous": {"amount": 23, "label": "unlabeled"},
        "missing": {"amount": 0, "label": "missing"},
    }
    archives = []

    def verify(command):
        for key, expected in confirmed.items():
            run = subprocess.run(command, input=key, capture_output=True, text=True, timeout=30)
            assert run.returncode == 0 and not run.stderr and json.loads(run.stdout) == expected, run

    for i, front in enumerate(frontends):
        source.write_text(text + invoice, encoding="utf-8")
        verify([*front, "run", source, "--edition", PREVIEW])
        archive = tmp_path / f"nested-{i}.hive"
        built = invoke(front, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 0, built
        approved = archive.read_bytes()
        archives.append(archive)
        for invalid, diagnostic in (
            ("let bad: Int = invoice.label ?? 0\n", "E_TYPE"),
            ("let bad: Int = invoice.tax\n", "has no field tax"),
        ):
            source.write_text(text + invalid, encoding="utf-8")
            check = invoke(front, source, "check")
            assert check.returncode == 1 and diagnostic in check.stderr, check
            denied = invoke(front, source, "build", PREVIEW, "--target", "hive", "-o", archive)
            assert denied.returncode == 1 and diagnostic in denied.stderr, denied
            assert archive.read_bytes() == approved
    source.unlink()
    for archive in archives:
        verify([*frontends[1], "run", archive])


def test_preview_runtime_key_widens_at_annotations_not_untyped_reads(tmp_path, frontends):
    source = tmp_path / "rates.bee"
    source.write_text('''let ledger = {a = {value = 1, rates = [1], optional = 7},
              b = {value = 2.5, rates = [2.5], optional = 3.25}}
let key: Text = read_input()
let chosen = ledger[key] ?? {value = 0.0, rates = [0.0], optional = none}
let raw = chosen.value
let amount: Float = raw
let rates: List[Float] = chosen.rates
let optional: Option[Float] = chosen.optional
let scoped = let v: Float = chosen.value in v
print raw
print amount
print write_typed_json(chosen.rates)
print write_typed_json(rates)
print write_typed_json(optional)
print scoped
''', encoding="utf-8")
    expected = {
        "a": "1\n1.0\n[1]\n[1.0]\n7.0\n1.0\n",
        "b": "2.5\n2.5\n[2.5]\n[2.5]\n3.25\n2.5\n",
        "missing": "0.0\n0.0\n[0.0]\n[0.0]\nnull\n0.0\n",
    }

    def verify(command):
        for key, stdout in expected.items():
            run = subprocess.run(command, input=key, capture_output=True, text=True, timeout=30)
            assert (run.returncode, run.stdout, run.stderr) == (0, stdout, ""), run

    archives = []
    for i, frontend in enumerate(frontends):
        verify([*frontend, "run", source, "--edition", PREVIEW])
        archive = tmp_path / f"rates-{i}.hive"
        result = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert result.returncode == 0, result
        archives.append(archive)
    source.unlink()
    for archive in archives:
        verify([*frontends[1], "run", archive])

def test_preview_contextual_decoder_checks_float_list_once(tmp_path, frontends):
    source = tmp_path / "decoded.bee"
    source.write_text('let readings: List[Float] = read_json(read_input())\n'
                      'print write_typed_json(readings)\n', encoding="utf-8")
    engine = frontends[1]
    ir = tmp_path / "decoded.comb"
    result = invoke(engine, source, "build", PREVIEW, "--target", "comb", "-o", ir)
    assert result.returncode == 0, result
    statements = json.loads(ir.read_bytes())["statements"]
    decoded = next(s["expression"] for s in statements if s.get("name") == "readings")
    assert decoded["op"] == "builtin_from_json_preview"
    for front in frontends:
        command = [*front, "run", source, "--edition", PREVIEW]
        for given, expected in (('[1, -0.0, 3.5]', "[1.0, -0.0, 3.5]\n"), ('[]', "[]\n")):
            accepted = subprocess.run(command, input=given, capture_output=True, text=True, timeout=30)
            assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, expected, ""), accepted
        denied = subprocess.run(command, input='[1, "wrong"]', capture_output=True, text=True, timeout=30)
        assert denied.returncode and not denied.stdout and "expected float" in denied.stderr.lower(), denied
