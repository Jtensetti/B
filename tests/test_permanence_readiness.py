import gzip
import json
from pathlib import Path
import runpy
import shutil

import pytest


ROOT = Path(__file__).resolve().parents[1]
AUDIT = runpy.run_path(str(ROOT / "experiments/permanence/check_study_readiness.py"))
UPSTREAM = ROOT / "experiments/blind-library-upgrades/upstream-1"


def test_public_receipts_are_consistent_but_do_not_attest_study_results():
    source = AUDIT["audit_sources"](UPSTREAM)
    maintenance = AUDIT["audit_maintenance"](ROOT)
    assert source["receipts_verified"] > 0
    assert "not enrolled cases or results" in source["scope"]
    assert maintenance["registered_files_checked"] > 0
    assert "not image availability or solver outcomes" in maintenance["scope"]


def test_source_receipt_detects_a_missing_rank_even_if_outer_hashes_match(tmp_path):
    filename = "old-source-receipts.jsonl.gz"
    data = gzip.decompress((UPSTREAM / filename).read_bytes())
    lines = data.splitlines(keepends=True)
    lines[1] = lines[0]
    changed = b"".join(lines)
    compressed = gzip.compress(changed)
    (tmp_path / filename).write_bytes(compressed)
    manifest = json.loads((UPSTREAM / "source-availability.json").read_bytes())
    manifest.update(compressed_receipts_sha256=AUDIT["sha"](compressed),
                    uncompressed_receipts_sha256=AUDIT["sha"](changed))
    (tmp_path / "source-availability.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="sequence differs at rank 2"):
        AUDIT["audit_sources"](tmp_path)


def test_maintenance_receipt_rejects_modified_registered_file(tmp_path):
    series = Path("experiments/maintenance-haiku/series-1")
    shutil.copytree(ROOT / series, tmp_path / series)
    for artifact in (".github/workflows/maintenance-haiku.yml", "experiments/sibling/checks.py"):
        target = tmp_path / artifact
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / artifact, target)
    before = AUDIT["audit_maintenance"](tmp_path)
    assert before["registered_files_checked"] > 0
    path = tmp_path / series / "changes.json"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="maintenance input differs: changes.json"):
        AUDIT["audit_maintenance"](tmp_path)
