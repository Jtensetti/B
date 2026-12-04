"""Experimental, build-time Comb-to-Go lowering for typed text kernels."""
import json
from pathlib import Path
import sys

TYPES = {"Text": "string", "Bool": "bool", "Int": "int64", "List[Text]": "[]string", "List[Int]": "[]int64",
         "Option[Text]": "*string", "None": "*string", "RawCue": "beeRawCue", "List[Any]": "[]string"}
SCALAR = {"Text", "Bool", "Int"}
CUE = (("line","Int"),("id","Text"),("start","Int"),("end","Int"),("text","Text"),("valid","Bool"))

class Reject(ValueError):
    pass

def need(ok, note):
    if not ok:
        raise Reject(note)

class Lower:
    def __init__(self, p):
        need(p.get("schema") == "bir" and p.get("version") == 2, "expected ordinary checked Comb")
        need(not any(p.get(key) for key in ("foreign_symbols", "links", "modules")), "no foreign or linked code")
        functions = [s for s in p["statements"] if s["op"] == "fn"]
        self.funcs = {s["name"]: (f"beeK{i}", s) for i, s in enumerate(functions)}
        need(len(self.funcs) == len(functions), "duplicate functions")
        self.done = {}
        self.visiting = set()
        self.next_var = 0
        self.records = {r["name"]: r["fields"] for r in p.get("records", [])}

    def function(self, name):
        need(name in self.funcs and name not in self.visiting, f"unknown or recursive function {name}")
        label, fn = self.funcs[name]
        if name in self.done:
            return label, fn
        need(not fn.get("requires") and not fn.get("ensures"), "contracts need the interpreter")
        params = fn.get("parameters", [])
        need(fn["type"] in SCALAR | {"Option[Text]", "List[Text]", "RawCue"} and all(p["type"] in SCALAR for p in params), "primitive kernel signature only")
        args = {p["name"]: (f"p{i}", p["type"]) for i, p in enumerate(params)}
        need(len(args) == len(params), "duplicate parameters")
        if name == "make_raw_cue":
            need("lines" not in args, "captured lines shadow a parameter")
            args["lines"] = ("capturedLines", "List[Text]")
        self.visiting.add(name)
        code, result = self.expr(fn["expression"], args)
        self.visiting.remove(name)
        need(result == fn["type"], "return type mismatch")
        signature = ", ".join(f"{n} {TYPES[t]}" for n, t in args.values())
        self.done[name] = f"func {label}({signature}) {TYPES[result]} {{ return {code} }}"
        return label, fn

    def convert(self, code, actual, wanted):
        if wanted == actual or (wanted == "Option[Text]" and actual == "None"):
            return code
        if wanted == "List[Text]" and actual == "List[Any]" and code == "[]string(nil)":
            return code
        if wanted == "Option[Text]" and actual == "Text":
            return f"bee_some({code})"
        raise Reject(f"cannot lower {actual} as {wanted}")

    def expr(self, e, env):
        op, t, v = e["op"], e.get("type"), e.get("value")
        a = e.get("operands", [])
        need(t in TYPES and not e.get("foreign"), f"unsupported type {t}")
        def children(expected):
            values = [self.expr(c, env) for c in a]
            need([kind for _, kind in values] == list(expected), f"bad operands for {op}/{v}")
            return [code for code, _ in values]
        if op == "name":
            need(not a and v in env and env[v][1] == t, "unresolved value")
            return env[v]
        if op == "literal" and t == "None" and v is None and not a:
            return "(*string)(nil)", t
        if op == "literal" and t in SCALAR:
            need(not a, "literal with operands")
            if t == "Text" and isinstance(v, str):
                need(not any(0xD800 <= ord(c) <= 0xDFFF for c in v), "literal contains an invalid scalar")
                literal = "".join(
                    json.dumps(c)[1:-1] if ord(c) <= 0xFFFF else "\\U%08x" % ord(c)
                    for c in v)
                return '"' + literal + '"', t
            if t == "Bool" and type(v) is bool:
                return str(v).lower(), t
            if t == "Int" and type(v) is int and -(2**63) <= v < 2**63:
                return f"int64({v})", t
        if op == "bind" and len(a) == 2:
            init, kind = self.expr(a[0], env)
            name = f"v{self.next_var}"
            self.next_var += 1
            # Names are generated, never interpolated from source identifiers.
            code, result = self.expr(a[1], {**env, v: (name, kind)})
            need(result == t, "bind type mismatch")
            return f"(func() {TYPES[t]} {{ {name} := {init}; _ = {name}; return {code} }})()", t
        if op == "conditional" and len(a) == 3:
            test, tt = self.expr(a[0], env)
            need(tt == "Bool", "bad condition")
            yes, no = (self.convert(*self.expr(piece, env), t) for piece in a[1:])
            return f"(func() {TYPES[t]} {{ if {test} {{ return {yes} }}; return {no} }})()", t
        if op in ("and", "or") and t == "Bool":
            x, y = children(("Bool", "Bool"))
            symbol = "&&" if op == "and" else "||"
            return f"({x} {symbol} {y})", t
        if op == "not" and t == "Bool":
            x, = children(("Bool",))
            return f"(!{x})", t
        if op == "cmp" and t == "Bool" and len(a) == 2:
            typ = a[0].get("type")
            need(typ in SCALAR and (v in ("==", "!=") or typ in ("Int", "Text") and v in ("<","<=",">",">=")), "unsupported comparison")
            x, y = children((typ, typ))
            return f"({x} {v} {y})", t
        if op == "add" and t == "Text":
            left, right = children(("Text", "Text"))
            return f"({left} + {right})", t
        if op == "list" and t == "List[Any]" and not a:
            return "[]string(nil)", t
        if op == "list" and t == "List[Text]":
            xs = children(("Text",)*len(a))
            return "[]string{" + ", ".join(xs) + "}", t
        if op == "record" and t == "RawCue":
            fields = self.records.get(t, [])
            need(tuple((f["name"], f["type"]) for f in fields) == CUE and list(v) == [k for k,_ in CUE], "record shape changed")
            xs = children(tuple(kind for _,kind in CUE))
            return "beeRawCue{" + ", ".join(xs) + "}", t
        if op == "each" and t in ("List[Int]", "List[Text]"):
            need(isinstance(v, dict) and v.get("shape") == "list" and len(v.get("binders", [])) == 1
                 and len(a) in (2,3), "unsupported comprehension")
            source = a[0]
            range_source = (source.get("op") == "core" and source.get("value") == "range"
                            and len(source.get("operands", [])) == 1)
            item = f"v{self.next_var}"
            self.next_var += 1
            if range_source:
                n, nt = self.expr(source["operands"][0], env)
                need(nt == "Int", "bad range")
                prefix = f"bound := bee_range_limit({n}); for {item}:=int64(0); {item}<bound; {item}++"
                binder = "Int"
            else:
                value, source_type = self.expr(source, env)
                need(source_type in ("List[Int]", "List[Text]"), "unsupported source type")
                prefix = f"for _, {item} := range {value}"
                binder = source_type[5:-1]
            local = {**env, v["binders"][0]: (item, binder)}
            body, bt = self.expr(a[1], local)
            need(bt == t[5:-1], "bad comprehension element")
            condition = ""
            if len(a) == 3:
                test, tt = self.expr(a[2], local)
                need(tt == "Bool", "bad comprehension condition")
                condition = f"if !({test}) {{ continue }};"
            return f"(func() {TYPES[t]} {{ var out {TYPES[t]}; {prefix} {{ _ = {item}; {condition} out = append(out, {body}) }}; return out }})()", t
        if op in ("neg", "add", "sub", "mul") and t == "Int":
            xs = children(("Int",) if op == "neg" else ("Int", "Int"))
            return f"bee_{op}({', '.join(xs)})", t
        if op == "coalesce" and t == "Text" and len(a) == 2:
            index, otherwise = a
            need(index["op"] == "index" and index.get("type") == "Option[Text]" and len(index["operands"]) == 2, "unsupported option")
            ls, ix = index["operands"]
            xs, first = self.expr(ls, env)
            i, second = self.expr(ix, env)
            fallback, ft = self.expr(otherwise, env)
            need((first, second, ft) == ("List[Text]", "Int", "Text"), "bad index")
            return f"bee_at({xs}, {i}, func() string {{ return {fallback} }})", t
        if op == "call" and a and a[0]["op"] == "name" and a[0].get("type") == "Function":
            name = a[0]["value"]
            need(name not in env and name != "make_raw_cue", "local or captured function value")
            label, fn = self.function(name)
            need(fn["type"] == t, "call return type mismatch")
            values = [self.expr(c, env) for c in a[1:]]
            need([kind for _,kind in values] == [p["type"] for p in fn.get("parameters", [])], "call argument type mismatch")
            return label + "(" + ", ".join(code for code,_ in values) + ")", t
        if op in ("core", "builtin"):
            words = {
                "str_split": ("bee_split", ("Text", "Text"), "List[Text]"),
                "str_replace": ("strings.ReplaceAll", ("Text", "Text", "Text"), "Text"),
                "to_int": ("bee_int", ("Text",), "Int"),
                "str_contains": ("strings.Contains", ("Text", "Text"), "Bool"),
                "str_starts": ("strings.HasPrefix", ("Text", "Text"), "Bool"),
                "str_ends": ("strings.HasSuffix", ("Text", "Text"), "Bool"),
                "str_join": ("strings.Join", ("List[Text]", "Text"), "Text"),
                "str_trim": ("bee_trim", ("Text",), "Text"),
                "max": ("max", ("Int", "Int"), "Int"),
            }
            if v == "len" and t == "Int" and len(a) == 1:
                kind = a[0].get("type")
                need(kind in ("Text", "List[Text]", "List[Int]"), "unsupported len")
                x, = children((kind,))
                fun = "utf8.RuneCountInString" if kind == "Text" else "len"
                return f"int64({fun}({x}))", t
            if v in words:
                impl, spec, result = words[v]
                need(result == t, "bad builtin result")
                return f"{impl}({', '.join(children(spec))})", t
        raise Reject(f"unsupported operation {op}/{v}/{t}")

PRELUDE = '''package main

import (
 "math"
 "strconv"
 "strings"
 "unicode/utf8"
)

type beeKernelBail struct{}
func bee_add(a, b int64) int64 {
 c := a+b
 if (b>0 && c<a) || (b<0 && c>a) { panic(beeKernelBail{}) }
 return c
}
func bee_sub(a, b int64) int64 {
 c := a-b
 if (b>0 && c>a) || (b<0 && c<a) { panic(beeKernelBail{}) }
 return c
}
func bee_neg(a int64) int64 {
 if a==math.MinInt64 { panic(beeKernelBail{}) }; return -a
}
func bee_mul(a,b int64) int64 {
 if (a == -1 && b == math.MinInt64) || (b == -1 && a == math.MinInt64) { panic(beeKernelBail{}) }
 c := a*b
 if b!=0 && c/b!=a { panic(beeKernelBail{}) }; return c
}
func bee_split(s, delim string) []string {
 if delim=="" { panic(beeKernelBail{}) }; return strings.Split(s,delim)
}
func bee_at(s []string, i int64, fallback func() string) string {
 if i < 0 { i += int64(len(s)) }
 if i < 0 || i >= int64(len(s)) { return fallback() }
 return s[int(i)]
}
func bee_int(s string) int64 {
 v, err := strconv.ParseInt(strings.TrimSpace(s),10,64)
 if err != nil { panic(beeKernelBail{}) }; return v
}
'''

def lower(program, markup=False, cues=False):
    emit = Lower(program)
    label, fn = emit.function("__m_vtt__clock_value" if markup else "clock_value")
    need(fn["type"] == "Int" and [p["type"] for p in fn["parameters"]] == ["Text"], "entry must take Text and return Int")
    adapter = f"""
func compiledClock(s string) (answer int64, ok bool) {{
 defer func() {{ if p:=recover(); p!=nil {{
   if _, matched := p.(beeKernelBail); !matched {{ panic(p) }}
   ok = false
 }} }}()
 return {label}(s), true
}}
"""
    helpers = ""
    if markup:
        plain, declaration = emit.function("plain")
        sound, _ = emit.function("sound_effect")
        need(declaration["type"] == "Option[Text]", "plain must return optional text")
        helpers = f"""
func bee_some(s string) *string {{ return &s }}
func bee_trim(s string) string {{ return strings.TrimFunc(s,bWhitespace) }}
func bee_range_limit(n int64) int64 {{
  if n > 1<<20 {{ panic(beeKernelBail{{}}) }}
  return n
}}
func compiledPlain(s string) (text *string, ok bool) {{
 defer func() {{ if p:=recover(); p!=nil {{
   if _, matched := p.(beeKernelBail); !matched {{ panic(p) }}
   ok = false
 }} }}()
 return {plain}(s), true
}}
func compiledEffect(s string) (answer bool) {{ return {sound}(s) }}
"""
    if cues:
        need(markup, "cue lowering requires previous stages")
        label, declaration = emit.function("make_raw_cue")
        need(declaration["type"] == "RawCue" and [p["type"] for p in declaration["parameters"]] == ["Int","Int"],
             "cue must have the known type")
        fields = "; ".join(f"{name} {TYPES[kind]}" for name,kind in CUE)
        helpers += f"""
type beeRawCue struct {{ {fields} }}
func compiledCue(lo, hi int64, lines []string) (value beeRawCue, ok bool) {{
 defer func() {{ if p:=recover(); p!=nil {{
   if _, matched := p.(beeKernelBail); !matched {{ panic(p) }}
   ok = false
 }} }}()
 return {label}(lo,hi,lines), true
}}
"""
    return PRELUDE + "\n".join(emit.done.values()) + adapter + helpers

if __name__ == "__main__":
    print(lower(json.loads(Path(sys.argv[1]).read_text())), end="")
