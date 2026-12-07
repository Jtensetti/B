"""A Preview Hive's generated Go host does not record the builder's local paths."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

import pytest

from b_lang import bpack, native


@pytest.mark.skipif(os.name == "nt", reason="snapshot uses Unix directory links")
def test_preview_go_host_matches_between_distinct_checkouts(tmp_path):
    pytest.importorskip("PyInstaller")
    if not shutil.which("go"):
        pytest.skip("requires Go for a real provider build")
    engine = native.engine()
    manifests = []
    deliveries = []
    roots = []
    for label in ("first alpha", "second beta"):
        root = tmp_path / label
        roots.append(root)
        module = root / "local policy"
        data = root / "provider assets"
        module.mkdir(parents=True)
        data.mkdir()
        (module / "go.mod").write_text(
            'module bee.example/policy\n\ngo 1.22\n'
            'require bee.example/assets v1.2.3\n'
            'replace bee.example/assets v1.2.3 => "../provider assets"\n', encoding="utf-8")
        (module / "policy.go").write_text(
            'package policy\nimport "bee.example/assets"\n'
            'func Label() string { return assets.Value() }\n', encoding="utf-8")
        (data / "go.mod").write_text("module bee.example/assets\n\ngo 1.22\n", encoding="utf-8")
        (data / "asset.go").write_text(
            'package assets\nimport _ "embed"\n\n//go:embed label.txt\n'
            'var text string\nfunc Value() string { return text }\n', encoding="utf-8")
        (data / "label.txt").write_text("Räksmörgås 🐝", encoding="utf-8")
        bee = root / "app.bee"
        bee.write_text('use go:"./local policy" as p\nprint p.Label()\n', encoding="utf-8")
        bundle = root / "app.hive"
        bpack.build(bee, bundle, edition="0.39-preview", strict=True)
        delivered = tmp_path / f"{label}.hive"
        bundle.rename(delivered)
        deliveries.append(delivered)
        with ZipFile(delivered) as archive:
            meta = json.loads(archive.read("bpack.json"))
            files = [row for target in meta["targets"] for row in target["files"] if row["path"] == "hosts/go-0"]
            assert len(files) == 1
            payload = archive.read("blobs/" + files[0]["sha256"])
            assert str(root).encode("utf-8") not in payload
            manifests.append(files[0])
    assert manifests[0] == manifests[1]
    for root in roots:
        shutil.rmtree(root)
    for i, path in enumerate(deliveries):
        result = subprocess.run([engine, "run", path], cwd=tmp_path,
                                env={"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / f"cache-{i}")},
                                capture_output=True, timeout=60)
        assert (result.returncode, result.stdout, result.stderr) == (0, "Räksmörgås 🐝\n".encode(), b""), result
