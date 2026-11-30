"""Record the grammar features present in each of the original B source readers."""
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def available_words():
    # Use valid calls so a new built-in can never leak into an earlier edition
    # just because it is present in the current execution engine.
    from b_lang.compiler import compile_b
    from b_lang.types import BError
    probes = {
        "": "stdin_text read_line",
        "1": "abs ceil floor range round scalar text to_float to_int to_text to_json json_encode",
        "1.5": "round_away round_even",
        "1, 2": "min max div_euclid rem_euclid rem_trunc",
        '"x"': "len upper lower trim str_upper str_lower str_trim",
        '"xx", "x"': "str_contains str_starts str_ends str_split",
        '"xx", "x", "y"': "str_replace",
        '["x"], ","': "join str_join",
        "[1, 2]": "sum sorted",
        '{"a": 1}': "keys values",
    }
    sources = {w: f"print {w}({args})" for args, words in probes.items() for w in words.split()}
    sources["from_json"] = 'let parsed: Int = from_json("1")'
    words = []
    for name, source in sources.items():
        try:
            compile_b(source)
        except BError:
            continue
        words.append("word_" + name)
    return words


def snapshot():
    from b_lang.editions import catalog, reader
    rules = {}
    editions = {}
    for edition, metadata in catalog().items():
        source = subprocess.check_output(
            ["git", "show", f"{metadata['commit']}:b_lang/syntax.lark"], cwd=ROOT, text=True
        )
        names = set(re.findall(r"->\s*(\w+)", source))
        names.update(re.findall(r"^(\w+):", source, re.MULTILINE))
        if r"\w+" in source.partition("NAME:")[-1].splitlines()[0]:
            names.add("unicode_names")
        with reader(edition) as path:
            output = subprocess.check_output([sys.executable, "-I", __file__, "--words", str(path)], text=True)
        names.update(json.loads(output))
        profile = " ".join(sorted(names))
        editions[edition] = rules.setdefault(profile, len(rules))
    return {"editions": editions, "profiles": list(rules)}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--words":
        sys.path.insert(0, sys.argv[2])
        print(json.dumps(available_words()))
        raise SystemExit(0)
    path = ROOT / "b_lang/nativevm/source-editions.json"
    path.write_text(json.dumps(snapshot(), indent=2) + "\n", encoding="utf-8")
