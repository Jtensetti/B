import json
from pathlib import Path
import shutil
import subprocess
import sys

from b_lang import model, parser_tables


ROOT = Path(__file__).resolve().parents[1]


def test_packaged_tables_match_fresh_grammar_analysis():
    subprocess.run([sys.executable, str(ROOT / "scripts/freeze_parser.py"), "--check"], check=True)
    sample = "unit ticks\nlet elapsed = (\n3 as ticks\n)\nprint elapsed"
    positioned = model.positioned_parser().parse(sample)
    assert model._PARSER.source_path == "<deserialized>"
    assert model.positioned_parser().source_path == "<deserialized>"
    assert positioned == model._PARSER.parse(sample)
    assert positioned.meta.end_pos == len(sample)


def test_edited_grammar_uses_a_fresh_parser(monkeypatch):
    source = model._GRAMMAR + '\n// syntax changed in this checkout\n'
    monkeypatch.setattr(model, "_GRAMMAR", source)
    parser = model._source_parser()
    assert parser.source_grammar == source
    assert parser.parse("print 42") == model._PARSER.parse("print 42")


def test_missing_damaged_or_incompatible_resource_uses_fallback(tmp_path):
    def load():
        return parser_tables.load_tables(model._SourceParser, model._GRAMMAR, model._JoinLines(), False, tmp_path)

    assert load() is None
    package = ROOT / "b_lang"
    manifest_path = tmp_path / "parser-table.json"
    shutil.copyfile(package / manifest_path.name, manifest_path)
    payload = tmp_path / "parser-table.xz"
    payload.write_bytes(b"damaged")
    assert load() is None
    shutil.copyfile(package / payload.name, payload)
    manifest = json.loads(manifest_path.read_bytes())
    manifest["inputs"]["lark"] = "different"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert load() is None
