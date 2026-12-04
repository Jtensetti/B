"""Experimental, build-time Comb-to-Go lowering for typed text kernels."""
import json
from pathlib import Path
import sys

TYPES = {"Text": "string", "Bool": "bool", "Int": "int64", "List[Text]": "[]string"}
SCALAR = {"Text", "Bool", "Int"}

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

    def function(self, name):
        need(name in self.funcs and name not in self.visiting, f"unknown or recursive function {name}")
        label, fn = self.funcs[name]
        if name in self.done:
            return label, fn
        need(not fn.get("requires") and not fn.get("ensures"), "contracts need the interpreter")
        params = fn.get("parameters", [])
        need(fn["type"] in SCALAR and all(p["type"] in SCALAR for p in params), "primitive kernel signature only")
        args = {p["name"]: (f"p{i}", p["type"]) for i, p in enumerate(params)}
        need(len(args) == len(params), "duplicate parameters")
        self.visiting.add(name)
        code, result = self.expr(fn["expression"], args)
        self.visiting.remove(name)
        need(result == fn["type"], "return type mismatch")
        signature = ", ".join(f"{n} {TYPES[t]}" for n, t in args.values())
        self.done[name] = f"func {label}({signature}) {TYPES[result]} {{ return {code} }}"
        return label, fn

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
            test, yes, no = children(("Bool", t, t))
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
        if op in ("neg", "add", "mul") and t == "Int":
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
            need(name not in env, "local function value")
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
            }
            if v == "len" and t == "Int" and len(a) == 1:
                kind = a[0].get("type")
                need(kind in ("Text", "List[Text]"), "unsupported len")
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

def lower(program):
    emit = Lower(program)
    label, fn = emit.function("clock_value")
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
    return PRELUDE + "\n".join(emit.done.values()) + adapter

if __name__ == "__main__":
    print(lower(json.loads(Path(sys.argv[1]).read_text())), end="")
