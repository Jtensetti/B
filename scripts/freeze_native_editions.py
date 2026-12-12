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
    from b_lang import types
    from b_lang.types import BError
    probes = {
        "": "stdin_text read_line",
        "1": "abs ceil floor range round scalar text to_float to_int to_text to_json json_encode",
        "1.5": "round_away round_even",
        "1, 2": "min max div_euclid rem_euclid rem_trunc",
        "0.1, 0.2": "money_add money_sub money_mul",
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
    conversions = {
        "list": ("[1, 2.5]", lambda x: type(x[0]) is float),
        "dict": ('{"a": 1, "b": 2.5}', lambda x: type(x["a"]) is float),
        "conditional": ("if true then 1 else 2.5", lambda x: type(x) is float),
        "coalesce": ("(if true then 1 else none) ?? 2.5", lambda x: type(x) is float),
        "concat": ("[1.5] + [2]", lambda x: type(x[-1]) is float),
        "minmax": ("max(1, 0.5)", lambda x: type(x) is float),
        "literal_none": ("none ?? 2", lambda x: x is None),
    }
    for name, (expr, matches) in conversions.items():
        try:
            result = compile_b(f"let value = {expr}")
        except BError:
            continue
        ns = {}
        exec(result.code, ns)
        if matches(ns["value"]):
            words.append("widen_" + name)
    try:
        tagged = compile_b("unit Widget\nfn preserve(x: Widget) -> Widget = x\nlet value = preserve(2.0 as Widget)")
    except BError:
        pass
    else:
        if any(s.get("name") == "preserve" and s.get("type") == "Float[Widget]"
               for s in tagged.ir.to_dict()["statements"]):
            words.append("bare_unit_tag")
            words.extend("visual_tag_" + name for name in getattr(types, "BUILTIN_VISUAL_UNITS", ()))
    # Literals can be folded exactly even by old readers. Function parameters
    # exercise the arithmetic actually emitted for a runtime Money value.
    money = ("fn add_fee(x: Money[SEK], y: Money[SEK]) -> Money[SEK] pure = x + y\n"
             "let value = add_fee(0.1 SEK, 0.2 SEK) as SEK")
    try:
        result = compile_b(money)
    except BError:
        pass
    else:
        ns = {}
        exec(result.code, ns)
        if ns["value"] == 0.3:
            words.append("decimal_money")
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
        if edition in {"0.38", "0.39-preview"}:
            names.add("renamed_core_words")
        if edition == "0.39-preview":
            names.update(("conditional_dynamic_parity", "euclidean_zero_check", "flow_option_operands", "flow_summary_guards", "guard_coalesce_fallback", "guard_dynamic_boolean", "json_context_optional", "json_typed_output", "list_membership_parity", "match_binder_checks", "match_dynamic_parity", "order_bool_lists", "order_cmp_checks", "order_pair_checks", "record_constructor_parity", "record_update_parity", "record_known_key_types", "round_preserve_int", "scoped_numeric_proofs", "typed_dict_literals", "typed_list_comprehensions", "typed_list_literals", "widen_match"))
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
