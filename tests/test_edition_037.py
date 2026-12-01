"""Archived 0.37 source semantics and previously deployed unmarked routes."""
import json
import subprocess
import sys

import pytest

from b_lang import native


def b(*argv):
    return subprocess.check_output([sys.executable, "-m", "b_lang.cli", *argv], text=True)


@pytest.mark.parametrize(("edition", "hosted", "compiled", "marker"), [
    (None, "0.3", "0.30000000000000004", "0.33"),
    ("0.33", "0.30000000000000004", "0.30000000000000004", "0.33"),
    ("0.37", "0.3", "0.3", "0.37"),
])
def test_money_preserves_entry_point_and_declared_edition(tmp_path, edition, hosted, compiled, marker):
    source = tmp_path / "money.bee"
    source.write_text("fn add_fee(x: Money[SEK], y: Money[SEK]) -> Money[SEK] pure = x + y\n"
                      "print add_fee(0.1 SEK, 0.2 SEK) as SEK\n")
    args = ["--edition", edition] if edition else []
    assert b("run", source, *args).strip() == hosted
    assert json.loads(b("ir", source, *args))["language_edition"] == (edition or "0.37")
    bir = tmp_path / "money.bir"
    b("build", source, "--target", "bir", "-o", bir, *args)
    assert json.loads(bir.read_bytes())["language_edition"] == marker
    assert subprocess.check_output([native.engine(), "run", bir], text=True).strip() == compiled


def test_manifest_037_imports_relative_to_archived_client(tmp_path):
    (tmp_path / "b.toml").write_text('[language]\nedition = "0.37"\n')
    module = tmp_path / "lib.bee"
    module.write_text("fn double(n: Int) -> Int pure = n+n\n")
    client = tmp_path / "client.bee"
    client.write_text('import "./lib.bee" as m\nprint m.double(6)\n')
    assert b("run", client) == "12\n"
    ir = json.loads(b("ir", client))
    assert ir["language_edition"] == "0.37"
    out = tmp_path / "archived.bir"
    b("build", client, "--target", "bir", "-o", out)
    # The same archived local import can be inside an embedded library.
    provider = tmp_path / "rates.bee"
    provider.write_text('import "./lib.bee" as m\nfn price(n: Int) -> Int = m.double(n)\n')
    library = tmp_path / "rates.bir"
    b("build", provider, "--target", "bir", "-o", library)
    provider.unlink()
    module.unlink()
    client.unlink()
    engine = native.engine()
    assert subprocess.check_output([engine, "run", out], text=True) == "12\n"
    client.write_text("fn old(n: Int) -> Int = n\nprint old(8)\n")
    linked = tmp_path / "linked.bir"
    subprocess.run([engine, "build", client, "--library", f"rates={library}", "--bind", "old=rates.price",
                    "--target", "bir", "-o", linked], check=True)
    library.unlink()
    assert subprocess.check_output([engine, "run", linked], text=True) == "16\n"


def test_verified_calls_and_local_module_share_the_frozen_reader(tmp_path):
    (tmp_path / "b.toml").write_text('[language]\nedition = "0.37"\n')
    (tmp_path / "lib.bee").write_text("fn double(x: Int) -> Int pure = x+x\n")
    client = tmp_path / "client.bee"
    client.write_text('import "./lib.bee" as m\nuse py:math as math\nprint m.double(6)\nprint math.sqrt(4.0)\n')
    cases = tmp_path / "calls.json"
    cases.write_text('{"py:math.sqrt": [[4.0]]}')
    b("qualify", client, "--cases", cases)
    assert b("run", client) == "12\n2.0\n"


def test_snapshot_reader_roundtrips_binary_and_text_replacements(tmp_path, monkeypatch):
    import hashlib
    import lzma
    from pathlib import Path
    from runpy import run_path
    from b_lang import editions

    root = Path(__file__).resolve().parents[1]
    delta = run_path(str(root / "scripts/freeze_editions.py"))["delta"]
    binary = (root / "b_lang/parser-table.xz").read_bytes()
    versions = [binary, binary + b"\0", "rad\r\n".encode(), "ändrad\n".encode(), binary, None]
    catalog = {}
    parent = None
    old = None
    for i, contents in enumerate(versions):
        name = str(i)
        edits = None if contents is None else delta(old, contents)
        packed = lzma.compress(json.dumps({"b_lang/table": edits}).encode())
        (tmp_path / f"{name}.xz").write_bytes(packed)
        catalog[name] = {"parent": parent, "sha256": hashlib.sha256(packed).hexdigest()}
        parent = name
        old = contents
    (tmp_path / "catalog.json").write_text(json.dumps(catalog))
    monkeypatch.setattr(editions, "READERS", tmp_path)
    for i, expected in enumerate(versions):
        with editions.reader(str(i)) as reader:
            path = reader / "b_lang/table"
            assert (path.read_bytes() if path.exists() else None) == expected
