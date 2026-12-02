"""Public aliases for existing builtins. The aliases never enter BIR."""
from functools import cache
import json
from pathlib import Path


@cache
def aliases() -> dict[str, str]:
    return json.loads(Path(__file__).with_name("nativevm").joinpath("source-words.json").read_text(encoding="utf-8"))


@cache
def original_words() -> dict[str, str]:
    words = {old: new for new, old in aliases().items()}
    words.update({old: words[canonical] for old, canonical in {
        "contains": "str_contains", "starts_with": "str_starts", "ends_with": "str_ends",
        "split": "str_split", "replace": "str_replace", "min_of": "min", "max_of": "max",
    }.items()})
    return words
