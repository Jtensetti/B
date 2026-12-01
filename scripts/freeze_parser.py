"""Regenerate the packaged LALR analysis, or verify it with --check."""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import sys

from lark.grammar import Rule
from lark.lexer import TerminalDef
from lark.utils import SerializeMemoizer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b_lang.model import _GRAMMAR, _JoinLines, _SourceParser
from b_lang.parser_tables import PARSER_OPTIONS, parser_inputs


def freeze():
    postlex = _JoinLines()
    parser = _SourceParser(_GRAMMAR, **PARSER_OPTIONS, postlex=postlex)
    # Lark assigns memo, token and state numbers in hash-dependent order.
    # Preassign memo IDs and traverse shifts in lexicographic token order.
    memo = SerializeMemoizer((TerminalDef, Rule))
    for obj in sorted(parser.terminals, key=lambda t: t.name) + sorted(parser.rules, key=str):
        memo.memoized.get(obj)
    data = parser.serialize(memo)
    data["options"]["postlex"] = None  # The live postlexer is supplied on load.
    table = data["parser"]["parser"]
    names = table["tokens"]
    token_ids = {name: idx for idx, name in enumerate(sorted(names.values()))}
    order = [table["start_states"]["start"]]
    state_ids = {order[0]: 0}
    states = {}
    for idx, original in enumerate(order):
        actions = sorted((names[t], action) for t, action in table["states"][original].items())
        entry = {}
        for name, (reduce, arg) in actions:
            if not reduce:
                if arg not in state_ids:
                    state_ids[arg] = len(order)
                    order.append(arg)
                arg = state_ids[arg]
            entry[token_ids[name]] = (reduce, arg)
        states[idx] = entry
    assert len(order) == len(table["states"])
    table["states"] = states
    table["tokens"] = {v: k for k, v in token_ids.items()}
    for label in ("start_states", "end_states"):
        table[label] = {k: state_ids[v] for k, v in table[label].items()}
    text = json.dumps([data, memo.serialize()], sort_keys=True, separators=(",", ":"))
    payload = lzma.compress(text.encode())
    manifest = {"inputs": parser_inputs(_GRAMMAR, postlex), "sha256": hashlib.sha256(payload).hexdigest()}
    return {"parser-table.xz": payload, "parser-table.json": (json.dumps(manifest, indent=2) + "\n").encode()}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    for name, value in freeze().items():
        target = ROOT / "b_lang" / name
        if args.check:
            if not target.is_file() or target.read_bytes() != value:
                raise SystemExit(f"{name} is stale. Run python scripts/freeze_parser.py")
        else:
            target.write_bytes(value)


if __name__ == "__main__":
    main()
