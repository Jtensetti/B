"""Both compilers must seal the same payment rules for source-free replay."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from b_lang import native
from scripts.release_interop import replay


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "payment-reconciliation"
MAX_AMOUNT = 1_000_000_000_000


@pytest.fixture(scope="module", params=["standalone", "reference"])
def reconcile(request, tmp_path_factory):
    engine = Path(native.engine()).resolve()
    compiler = [engine] if request.param == "standalone" else [sys.executable, "-m", "b_lang.cli"]
    hive = tmp_path_factory.mktemp(request.param) / "journal.hive"
    subprocess.run([*compiler, "build", EXAMPLE / "journal.bee", "--edition", "0.39-preview",
                    "--target", "hive", "-o", hive], check=True, timeout=60)
    digest = hashlib.sha256(hive.read_bytes()).hexdigest()

    def run(data):
        return replay(engine, hive, digest, data)

    return run


def check_report(result, expected):
    assert result.returncode == 0 and not result.stderr, result
    report = json.loads(result.stdout)
    assert report == expected
    assert all(type(value) is int for value in report.values())


def check_refusal(result, error):
    assert result.returncode == 1 and not result.stdout, result
    assert result.stderr.startswith(error + b":"), result


def test_sample(reconcile):
    check_report(reconcile((EXAMPLE / "sample.json").read_bytes()),
                 dict(rows=3, sale_count=2, sale_ore=17500, refund_count=1,
                      refund_ore=2500, manual_count=1, net_ore=15000))


def test_empty_batch(reconcile):
    check_report(reconcile(b"[]"), dict(rows=0, sale_count=0, sale_ore=0, refund_count=0,
                                        refund_ore=0, manual_count=0, net_ore=0))


def test_maximum_refund(reconcile):
    row = dict(kind="refund", amount_ore=MAX_AMOUNT, control_ore=-MAX_AMOUNT, manual=True)
    check_report(reconcile(json.dumps([row]).encode()),
                 dict(rows=1, sale_count=0, sale_ore=0, refund_count=1,
                      refund_ore=MAX_AMOUNT, manual_count=1, net_ore=-MAX_AMOUNT))


@pytest.mark.parametrize("kinds", [("sale", "refund"), ("sale", "sale"), ("refund", "refund")])
def test_offsetting_errors_preserve_net_but_fail_each_posting(reconcile, kinds):
    rows = []
    for kind, amount, difference in zip(kinds, (12500, 2500), (1, -1)):
        signed = amount if kind == "sale" else -amount
        rows.append(dict(kind=kind, amount_ore=amount, control_ore=signed + difference, manual=False))
    check_refusal(reconcile(json.dumps(rows).encode()), b"E_ASSERT")


@pytest.mark.parametrize("changes, error", [
    (dict(amount_ore=MAX_AMOUNT + 1, control_ore=MAX_AMOUNT + 1), b"E_ASSERT"),
    (dict(amount_ore=0, control_ore=0), b"E_ASSERT"),
    (dict(kind="transfer"), b"E_ASSERT"),
    (dict(amount_ore=True), b"E_TYPE"),
    (dict(manual=1), b"E_TYPE"),
])
def test_bad_row_after_valid_row(reconcile, changes, error):
    sale = dict(kind="sale", amount_ore=2500, control_ore=2500, manual=False)
    check_refusal(reconcile(json.dumps([sale, {**sale, **changes}]).encode()), error)


def test_truncated_batch(reconcile):
    incomplete = (EXAMPLE / "sample.json").read_bytes().rstrip()[:-1]
    check_refusal(reconcile(incomplete), b"E_VALUE")
