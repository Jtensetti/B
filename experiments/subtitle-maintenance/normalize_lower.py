"""Experimental lowering for sequential, independent scalar replacements."""
from clock_lower import Lower, need


def node(op, kind, value=None, *args):
    out = {"op": op, "type": kind}
    if value is not None:
        out["value"] = value
    if args:
        out["operands"] = list(args)
    return out


class Normalize(Lower):
    def __init__(self, program):
        super().__init__(program, label_prefix="beeNormK")
        self.globals = {s["name"]: s["expression"] for s in program["statements"]
                        if s["op"] == "let"}
        self.maps = {}

    def function(self, name):
        if name not in ("mark_letters", "mark_breaks"):
            return super().function(name)
        label, fn = self.funcs[name]
        if name in self.done:
            return label, fn
        params = fn.get("parameters", [])
        need([p["type"] for p in params] == ["Text", "Int"] and fn["type"] == "Text"
             and not fn.get("requires") and not fn.get("ensures"), "replacement loop signature changed")
        text, index = (node("name", p["type"], p["name"]) for p in params)
        body = fn["expression"]
        table = body["operands"][0]["operands"][1]["operands"][0]
        replacement = body["operands"][2]["operands"][1]["operands"][2]
        need(table == node("name", "List[Text]", table.get("value"))
             and replacement == node("literal", "Text", replacement.get("value")), "not a constant table or replacement")
        need(body == node("conditional", "Text", None,
            node("cmp", "Bool", "==", index, node("core", "Int", "len", table)), text,
            node("call", "Text", None, node("name", "Function", name),
                node("core", "Text", "str_replace", text,
                    node("coalesce", "Text", None,
                        node("index", "Option[Text]", None, table, index), node("literal", "Text", "")),
                    replacement),
                node("add", "Int", None, index, node("literal", "Int", 1)))),
            "replacement loop changed")
        raw = self.globals[table["value"]]
        source = raw["operands"][0]["value"]
        need(raw == node("core", "List[Text]", "str_split", node("literal", "Text", source),
                         node("literal", "Text", " ")), "table is not a constant split")
        keys = source.split(" ")
        target = replacement["value"]
        need(all(len(k) == 1 for k in keys) and len(set(keys)) == len(keys)
             and len(target) == 1 and target not in keys, "replacements might interact")
        # No substring overlap: all keys are one Unicode scalar, and a replacement
        # can never create another key. Preserve bytes via Go's string replacer.
        pairs = ", ".join(self.expr(node("literal", "Text", v), {})[0]
                          for key in keys for v in (key, target))
        marker = label + "Table"
        self.done[name] = (f"var {marker} = strings.NewReplacer({pairs})\n"
                           f"func {label}(s string, i int64) string {{\n"
                           " if i != 0 { panic(beeKernelBail{}) }\n"
                           f" return {marker}.Replace(s)\n}}")
        return label, fn


def lower_normalize(program):
    emit = Normalize(program)
    label, fn = emit.function("normalize_words")
    need(fn["type"] == "Text" and [p["type"] for p in fn["parameters"]] == ["Text"],
         "normalizer must take Text and return Text")
    generated = "\n".join(emit.done.values())
    return generated + f"""
func compiledNormalize(s string) (text string, ok bool) {{
 defer func() {{ if p:=recover(); p!=nil {{
   if _, matched := p.(beeKernelBail); !matched {{ panic(p) }}
   ok = false
 }} }}()
 return {label}(s), true
}}
"""
