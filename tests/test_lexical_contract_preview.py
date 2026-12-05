"""Proof-required checking must not mix a local binding with its outer name."""
import json

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def proof(ref, path, edition=PREVIEW):
    result = invoke(ref, path, "check", edition, "--strict", "--require-proofs", "--json")
    report = json.loads(result.stdout)
    assert report["contract_analysis"]["obligations"], report
    return result, report


def test_preview_proves_the_local_divisor_and_keeps_old_editions(tmp_path, frontends):
    path = tmp_path / "invoice.bee"
    path.write_text("let divisor = 0\nlet cost: Float = let divisor = 4 in 12 / divisor\nprint cost\n")
    reference, native = frontends
    result, report = proof(reference, path)
    assert result.returncode == 0 and report["status"] == "accepted", report
    assert {ob["status"] for ob in report["contract_analysis"]["obligations"]} == {"proved"}
    legacy, frozen = proof(reference, path, "0.38")
    assert legacy.returncode == 1 and frozen["error"]["code"] == "E_PROOF_REQUIRED", frozen
    assert {ob["status"] for ob in frozen["contract_analysis"]["obligations"]} == {"refuted"}
    for cli in (reference, native):
        run = invoke(cli, path, "run")
        assert run.returncode == 0 and run.stdout == "3.0\n", run


@pytest.mark.parametrize(("name", "expected"), [("divisor", "unknown"), ("other", "proved")])
def test_preview_never_inherits_a_shadowed_branch_test(tmp_path, frontends, name, expected):
    path = tmp_path / "invoice.bee"
    path.write_text(
        "fn fee(divisor: Float, fresh: Float) -> Float = "
        f"if divisor != 0.0 then (let {name} = fresh in 12 / divisor) else 0.0\n"
    )
    result, report = proof(frontends[0], path)
    assert {ob["status"] for ob in report["contract_analysis"]["obligations"]} == {expected}, report
    if expected == "unknown":
        assert result.returncode == 1 and report["error"]["code"] == "E_PROOF_REQUIRED", report
    else:
        assert result.returncode == 0, report
