"""Load B's packaged Lark analysis, falling back to the grammar after edits."""
import hashlib
from importlib import resources
import json
import lzma

import lark

PARSER_OPTIONS = {"parser": "lalr", "maybe_placeholders": True}


def parser_inputs(grammar, postlex):
    common = resources.files("lark").joinpath("grammars/common.lark").read_text(encoding="utf-8")
    return {
        "lark": lark.__version__,
        "options": PARSER_OPTIONS,
        "grammar_sha256": hashlib.sha256(grammar.encode()).hexdigest(),
        "common_sha256": hashlib.sha256(common.encode()).hexdigest(),
        "always_accept": list(postlex.always_accept),
    }


def _numeric_keys(obj):
    # JSON stringifies Lark's integer state, token and memo dictionary keys.
    return {int(k) if k.isdecimal() else k: v for k, v in obj.items()}


def load_tables(parser_class, grammar, postlex, positioned, directory):
    try:
        manifest = json.loads(directory.joinpath("parser-table.json").read_bytes())
        if manifest["inputs"] != parser_inputs(grammar, postlex):
            return None
        payload = directory.joinpath("parser-table.xz").read_bytes()
        if hashlib.sha256(payload).hexdigest() != manifest["sha256"]:
            return None
        data, memo = json.loads(lzma.decompress(payload), object_hook=_numeric_keys)
        # Lark's standalone parser uses this dictionary API. No pickle loading.
        return parser_class._load_from_dict(data, memo, postlex=postlex, propagate_positions=positioned)
    except (OSError, ValueError, KeyError, TypeError, lzma.LZMAError):
        return None
