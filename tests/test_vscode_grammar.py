import json
from pathlib import Path


def test_vscode_bee_language_mode_and_grammar_are_namespaced():
    editor = Path(__file__).resolve().parents[1] / "editors" / "vscode" / "b-language"
    extension = json.loads((editor / "package.json").read_text(encoding="utf-8"))
    language, = extension["contributes"]["languages"]
    grammar, = extension["contributes"]["grammars"]
    syntax = json.loads((editor / grammar["path"]).read_text(encoding="utf-8"))

    assert language["id"] == grammar["language"] == "b-language"
    assert ".bee" in language["extensions"]
    assert grammar["scopeName"] == syntax["scopeName"] == "source.bee.jtensetti"
