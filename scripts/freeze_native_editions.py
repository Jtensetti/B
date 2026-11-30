"""Record the grammar features present in each of the original B source readers."""
import json
from pathlib import Path
import re
import subprocess

from b_lang.editions import catalog

ROOT = Path(__file__).resolve().parents[1]


def snapshot():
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
        profile = " ".join(sorted(names))
        editions[edition] = rules.setdefault(profile, len(rules))
    return {"editions": editions, "profiles": list(rules)}


if __name__ == "__main__":
    path = ROOT / "b_lang/nativevm/source-editions.json"
    path.write_text(json.dumps(snapshot(), indent=2) + "\n", encoding="utf-8")
