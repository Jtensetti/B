"""Independent JavaScript (Node.js) lowering backend consuming checked BIR.

Demonstrates that B's BIR is genuinely backend-neutral and not a thin Python
code generator. Lowers pure B programs (functions, records, units/currencies,
cases, summarize, ordered history counts, list comprehensions, contracts, and
direct `js:` imports) to standalone executable JavaScript with matching B semantics.
"""
from __future__ import annotations

import json
import keyword
from .history import order_comparison
from .ir import ExprIR, ProgramIR, StmtIR
from .types import BError, FLOAT, INT, Type, is_dim_float


_JS_RESERVED = frozenset({
    "break", "case", "catch", "class", "const", "continue", "debugger", "default",
    "delete", "do", "else", "enum", "export", "extends", "false", "finally", "for",
    "function", "if", "import", "in", "instanceof", "let", "new", "null", "return",
    "super", "switch", "this", "throw", "true", "try", "typeof", "var", "void",
    "while", "with", "yield", "await", "arguments", "eval",
})

_JS_TEXT_NUMBERS = r"""
function _b_parse_int(text) {
  const s = text.trim();
  if (!/^[+-]?[0-9]+$/.test(s)) throw new Error('Invalid Int text');
  const value = Number(s);
  if (!Number.isSafeInteger(value)) throw new Error('Int outside JavaScript exact range');
  return value;
}
function _b_parse_float(text) {
  const s = text.trim().replace(/(?<=[0-9])_(?=[0-9])/g, '');
  if (!s || /[^0-9.eE+-]/.test(s))
    throw new Error('Invalid decimal Float text');
  const value = Number(s);
  if (!Number.isFinite(value)) throw new Error('Non-finite Float');
  return value;
}
"""

_JS_RUNTIME = """\
'use strict';
const fs = require('node:fs');
function _b_mod(a, b) {
  if (b === 0) throw new Error('ZeroDivisionError: division by zero');
  return ((a % b) + b) % b;
}
function _b_div(a, b) {
  if (b === 0) throw new Error('ZeroDivisionError: division by zero');
  return a / b;
}
function _b_add(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) return a.concat(b);
  return a + b;
}
function _b_eq(a, b) {
  if (a === b) return true;
  if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((v, i) => _b_eq(v, b[i]));
  }
  if (Array.isArray(a) || Array.isArray(b)) return false;
  const ka = Object.keys(a), kb = Object.keys(b);
  return ka.length === kb.length && ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && _b_eq(a[k], b[k]));
}
function _b_cmp(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) {
    for (let i = 0; i < Math.min(a.length, b.length); i++) {
      const c = _b_cmp(a[i], b[i]);
      if (c !== 0) return c;
    }
    return a.length - b.length;
  }
  return a < b ? -1 : a > b ? 1 : 0;
}
function _b_b_len(x) {
  if (typeof x === 'string') return Array.from(x).length;
  if (Array.isArray(x)) return x.length;
  if (x && typeof x === 'object') return Object.keys(x).length;
  throw new Error('len: unsupported type');
}
function _b_b_abs(x) { return Math.abs(x); }
function _b_b_min(a, b) { return a <= b ? a : b; }
function _b_b_max(a, b) { return a >= b ? a : b; }
function _b_b_round_even(x) {
  if (!Number.isFinite(x)) throw new Error('Non-finite Float');
  const f = Math.floor(x);
  const diff = x - f;
  if (diff < 0.5) return f;
  if (diff > 0.5) return f + 1;
  return f % 2 === 0 ? f : f + 1;
}
function _b_round_int_places(x, d) {
  if (!Number.isSafeInteger(x) || !Number.isSafeInteger(d))
    throw new Error('Int outside JavaScript exact range');
  if (d >= 0) return x;
  if (d < -16) return 0;
  const n = BigInt(x), scale = 10n ** BigInt(-d);
  let q = n / scale;
  const r = n % scale, twice = 2n * (r < 0n ? -r : r);
  if (twice > scale || (twice === scale && q % 2n !== 0n)) q += n < 0n ? -1n : 1n;
  const out = Number(q * scale);
  if (!Number.isSafeInteger(out)) throw new Error('Int outside JavaScript exact range');
  return out;
}
function _b_b_round_away(x) {
  if (!Number.isFinite(x)) throw new Error('Non-finite Float');
  return x >= 0 ? Math.floor(x + 0.5) : Math.ceil(x - 0.5);
}
function _b_b_div_euclid(a, b) {
  if (b === 0) throw new Error('ZeroDivisionError');
  let q = Math.floor(a / b);
  const r = a - q * b;
  if (r < 0) q += (b < 0 ? 1 : -1);
  return q;
}
function _b_b_rem_euclid(a, b) { return a - _b_b_div_euclid(a, b) * b; }
function _b_b_rem_trunc(a, b) {
  if (b === 0) throw new Error('ZeroDivisionError');
  return a % b === 0 ? 0 : a % b;
}
function _b_b_scalar(x) { return x; }
function _b_b_to_text(x) {
  if (x === null) return 'none';
  if (typeof x === 'boolean') return x ? 'true' : 'false';
  return String(x);
}
function _b_b_to_float(x) {
  const f = Number(x);
  if (!Number.isFinite(f)) throw new Error('Non-finite Float');
  return f;
}
function _b_b_to_int(x) { return Math.trunc(x); }
function _b_b_to_fixed(x, d) { return Number(x).toFixed(d); }
function _b_b_clamp(x, lo, hi) { return x < lo ? lo : (x > hi ? hi : x); }
function _b_dec_parse(v) {
  const s = String(v).trim();
  if (s.includes('e') || s.includes('E')) return null;
  const neg = s.startsWith('-');
  const body = (neg || s.startsWith('+')) ? s.slice(1) : s;
  const dot = body.indexOf('.');
  const scale = dot < 0 ? 0 : body.length - dot - 1;
  const digits = dot < 0 ? body : body.slice(0, dot) + body.slice(dot + 1);
  return { m: (neg ? -1n : 1n) * BigInt(digits || '0'), s: scale };
}
function _b_dec_op(a, b, op) {
  const pa = _b_dec_parse(a), pb = _b_dec_parse(b);
  if (!pa || !pb) return op === '+' ? a + b : op === '-' ? a - b : a * b;
  let m, scale;
  if (op === '*') { m = pa.m * pb.m; scale = pa.s + pb.s; }
  else {
    scale = Math.max(pa.s, pb.s);
    const ma = pa.m * (10n ** BigInt(scale - pa.s));
    const mb = pb.m * (10n ** BigInt(scale - pb.s));
    m = op === '+' ? ma + mb : ma - mb;
  }
  const neg = m < 0n;
  const digits = (neg ? -m : m).toString().padStart(scale + 1, '0');
  const str = (neg ? '-' : '') + (scale === 0 ? digits : digits.slice(0, -scale) + '.' + digits.slice(-scale));
  return Number(str);
}
function _b_b_money_add(a, b) { return _b_dec_op(a, b, '+'); }
function _b_b_money_sub(a, b) { return _b_dec_op(a, b, '-'); }
function _b_b_money_mul(a, b) { return _b_dec_op(a, b, '*'); }
function _b_b_hex(raw) {
  const s = String(raw).trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(s)) return s;
  if (/^#[0-9a-f]{3}$/.test(s)) return '#' + s[1]+s[1]+s[2]+s[2]+s[3]+s[3];
  throw new Error('Invalid hex color: ' + raw);
}
function _b_b_rgb(r, g, b) {
  const h = (n) => Math.max(0, Math.min(255, Math.trunc(n))).toString(16).padStart(2, '0');
  return '#' + h(r) + h(g) + h(b);
}
function _b_lum(hexStr) {
  const c = _b_b_hex(hexStr);
  const chan = [parseInt(c.slice(1,3),16), parseInt(c.slice(3,5),16), parseInt(c.slice(5,7),16)].map((v) => {
    const s = v / 255;
    return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2];
}
function _b_b_contrast_ratio(fg, bg) {
  const l1 = _b_lum(fg), l2 = _b_lum(bg);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
function _b_b_stdin_text() { return fs.readFileSync(0, 'utf8'); }
function _b_b_json_encode(x) { return JSON.stringify(x); }
function _b_b_from_json(text) { return JSON.parse(text); }
function _b_b_str_contains(s, sub) { return s.includes(sub); }
function _b_b_str_starts(s, p) { return s.startsWith(p); }
function _b_b_str_ends(s, p) { return s.endsWith(p); }
function _b_b_str_lower(s) { return s.toLowerCase(); }
function _b_b_str_upper(s) { return s.toUpperCase(); }
function _b_b_str_trim(s) { return s.trim(); }
function _b_b_str_split(s, sep) { return s.split(sep); }
function _b_b_str_join(xs, sep) { return xs.join(sep); }
function _b_b_str_replace(s, oldS, newS) { return s.split(oldS).join(newS); }
function _b_print(x) {
  if (x === null) console.log('None');
  else if (typeof x === 'boolean') console.log(x ? 'True' : 'False');
  else if (typeof x === 'string') console.log(x);
  else console.log(JSON.stringify(x));
}
function _b_assert(cond, msg) { if (!cond) throw new Error(msg); }
function _b_guard(value, type) {
  const [name, ...args] = type;
  if (name === 'Any' || name === 'Color' || name === 'Style' || name === 'View' || name === 'SvgNode' || name === 'Action') return value;
  if (name === 'Option') return value === null ? null : _b_guard(value, args[0]);
  if ((name === 'Int' && Number.isSafeInteger(value)) ||
      (name === 'Float' && Number.isFinite(value)) ||
      (name === 'Bool' && typeof value === 'boolean') ||
      (name === 'Text' && typeof value === 'string') ||
      (name === 'None' && value === null)) return value;
  if (name === 'List' && Array.isArray(value)) return Array.from(value, v => _b_guard(v, args[0]));
  if (value !== null && typeof value === 'object' && !Array.isArray(value) &&
      [Object.prototype, null].includes(Object.getPrototypeOf(value))) {
    if (Object.hasOwn(value, '__tag') && Object.hasOwn(value, '__args')) return value;
    if (name === 'Dict') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, _b_guard(v, args[1])]));
    const fields = name === 'Record' ? args : _b_records.get(name);
    if (fields) return Object.fromEntries(fields.map(([key, fieldType]) => {
      if (Object.hasOwn(value, key)) return [key, _b_guard(value[key], fieldType)];
      if (fieldType[0] === 'Option') return [key, null];
      throw new TypeError(`Missing field ${key} for record ${name}`);
    }));
  }
  throw new TypeError(`Expected ${name} at B boundary`);
}
function _b_record_with(rec, updates) { return Object.assign({}, rec, updates); }
"""


def _descriptor(typ: Type) -> list:
    return [typ.name, *(_descriptor(arg) for arg in typ.args)]


def _js_guard(expression: str, typ: Type) -> str:
    return f"_b_guard({expression}, {json.dumps(_descriptor(typ))})"


def _js_name(name: str) -> str:
    if name in _JS_RESERVED or keyword.iskeyword(name):
        return "_b_name_" + name
    return name


class JavaScriptLowerer:
    def __init__(self):
        self._tmp = 0

    def _fresh(self, prefix: str) -> str:
        self._tmp += 1
        return f"_b_{prefix}_{self._tmp}"

    def expr(self, e: ExprIR) -> str:
        op, ch, data = e.op, e.operands, e.data
        if op == "literal":
            if type(data) is int and abs(data) > 2**53 - 1:
                raise BError("E_BACKEND", "Integer literal exceeds the JavaScript backend's exact range")
            return json.dumps(data)
        if op == "name":
            return _js_name(data)
        if op == "let_expr":
            b = _js_name(data)
            return f"((({b}) => ({self.expr(ch[1])}))({self.expr(ch[0])}))"
        if op == "list_comp":
            b = _js_name(data)
            src = self.expr(ch[0])
            elt = self.expr(ch[1])
            if len(ch) == 3:
                return f"({src}).filter(({b}) => ({self.expr(ch[2])})).map(({b}) => ({elt}))"
            return f"({src}).map(({b}) => ({elt}))"
        if op == "record_make":
            pairs = ", ".join(f"{json.dumps(f)}: {self.expr(c)}" for f, c in zip(data["fields"], ch))
            return f"({{{pairs}}})"
        if op == "record_field":
            return f"({self.expr(ch[0])})[{json.dumps(data)}]"
        if op == "record_with":
            pairs = ", ".join(f"{json.dumps(f)}: {self.expr(c)}" for f, c in zip(data, ch[1:]))
            return f"_b_record_with({self.expr(ch[0])}, {{{pairs}}})"
        if op == "enum_make":
            vals = ", ".join(self.expr(c) for c in ch)
            return f"({{ __tag: {json.dumps(data['variant'])}, __args: [{vals}] }})"
        if op == "match":
            scr = self._fresh("scrut")
            parts = [f"const {scr} = ({self.expr(ch[0])});"]
            for arm_node, (vname, binders) in zip(ch[1:], data["arms"]):
                binds = " ".join(
                    f"const {_js_name(b)} = {scr}.__args[{idx}];"
                    for idx, b in enumerate(binders) if b != "_"
                )
                body = f"{binds} return ({self.expr(arm_node)});"
                if vname is None:
                    parts.append(f"{{ {body} }}")
                else:
                    parts.append(f"if ({scr}.__tag === {json.dumps(vname)}) {{ {body} }}")
            return "(() => { " + " ".join(parts) + " throw new Error('Non-exhaustive match'); })()"
        if op == "record":
            pairs = ", ".join(f"{json.dumps(f)}: {self.expr(c)}" for f, c in zip(data, ch))
            return f"({{{pairs}}})"
        if op == "field":
            obj = self._fresh("rec")
            if e.typ.name == "Option":
                return f"((({obj}) => Object.prototype.hasOwnProperty.call({obj}, {json.dumps(data)}) ? {obj}[{json.dumps(data)}] : null)({self.expr(ch[0])}))"
            return f"({self.expr(ch[0])})[{json.dumps(data)}]"
        if op == "bind":
            b = _js_name(data)
            return f"((({b}) => ({self.expr(ch[1])}))({self.expr(ch[0])}))"
        if op == "each":
            shape = data["shape"]
            binders = data["binders"]
            src_kind = data["source"]
            src_js = self.expr(ch[0])
            idx = 1
            key_expr = ch[idx] if shape == "dict" else None
            if shape == "dict":
                idx += 1
            val_expr = ch[idx]
            cond_expr = ch[idx + 1] if data.get("condition") else None
            src_v = self._fresh("src")
            out_v = self._fresh("out")
            is_dict_src = src_kind == "Dict"
            if len(binders) == 2:
                b0, b1 = _js_name(binders[0]), _js_name(binders[1])
                loop = f"for (const [{b0}, {b1}] of Object.entries({src_v}))"
            else:
                b0 = _js_name(binders[0])
                iter_js = f"Object.keys({src_v})" if is_dict_src else src_v
                loop = f"for (const {b0} of {iter_js})"
            cond_js = f"if (!({self.expr(cond_expr)})) continue; " if cond_expr is not None else ""
            if shape == "dict":
                step = f"{out_v}[{self.expr(key_expr)}] = {self.expr(val_expr)};"
                init = "{}"
            else:
                step = f"{out_v}.push({self.expr(val_expr)});"
                init = "[]"
            return f"(() => {{ const {src_v} = {src_js}; const {out_v} = {init}; {loop} {{ {cond_js}{step} }} return {out_v}; }})()"
        if op == "contains":
            needle = self.expr(ch[0])
            hay = self.expr(ch[1])
            hv = self._fresh("hay")
            nv = self._fresh("ndl")
            return f"((({nv}, {hv}) => typeof {hv} === 'string' ? {hv}.includes({nv}) : Array.isArray({hv}) ? {hv}.some((_x) => _b_eq(_x, {nv})) : Object.prototype.hasOwnProperty.call({hv}, {nv}))({needle}, {hay}))"
        if op == "index":
            seq = self.expr(ch[0])
            pos = self.expr(ch[1])
            sv = self._fresh("seq")
            pv = self._fresh("pos")
            return f"((({sv}, {pv}) => {{ const _i = {pv} < 0 ? {sv}.length + {pv} : {pv}; return _i >= 0 && _i < {sv}.length ? {sv}[_i] : null; }})({seq}, {pos}))"
        if op == "builtin":
            args = ", ".join(self.expr(c) for c in ch)
            if data in ("to_int", "to_float") and ch[0].typ.name == "Text":
                return f"_b_parse_{'int' if data == 'to_int' else 'float'}({args})"
            return f"_b_b_{data}({args})"
        if op == "core":
            args = [self.expr(c) for c in ch]
            if data in ("len", "abs"):
                return f"_b_b_{data}({', '.join(args)})"
            if data in ("min", "max") and len(ch) == 2:
                return f"_b_b_{data}({args[0]}, {args[1]})"
            if data == "text":
                return f"_b_b_to_text({args[0]})"
            if data == "upper":
                return f"({args[0]}).toUpperCase()"
            if data == "lower":
                return f"({args[0]}).toLowerCase()"
            if data == "trim":
                return f"({args[0]}).trim()"
            if data == "join":
                return f"({args[0]}).join({args[1]})"
            if data == "keys":
                return f"Object.keys({args[0]})"
            if data == "values":
                return f"Object.values({args[0]})"
            if data == "sorted":
                return f"({args[0]}).slice().sort(_b_cmp)"
            if data == "sum":
                return f"({args[0]}).reduce((_a, _b) => _a + _b, 0)"
            if data == "min_of":
                return f"(((_xs) => _xs.length ? _xs.reduce((_a, _b) => _b_cmp(_a, _b) <= 0 ? _a : _b) : null)({args[0]}))"
            if data == "max_of":
                return f"(((_xs) => _xs.length ? _xs.reduce((_a, _b) => _b_cmp(_a, _b) >= 0 ? _a : _b) : null)({args[0]}))"
            if data == "round":
                if len(args) == 2:
                    if e.typ == INT:
                        return f"_b_round_int_places({args[0]}, {args[1]})"
                    return f"(((_x, _d) => {{ const _p = Math.pow(10, _d); return _b_b_round_even(_x * _p) / _p; }})({args[0]}, {args[1]}))"
                return f"_b_b_round_even({args[0]})"
            if data == "ceil":
                return f"Math.ceil({args[0]})"
            if data == "floor":
                return f"Math.floor({args[0]})"
            if data == "to_json":
                return f"JSON.stringify({args[0]})"
            if data == "range":
                if len(args) == 1:
                    return f"Array.from({{ length: Math.max(0, {args[0]}) }}, (_, _i) => _i)"
                return f"Array.from({{ length: Math.max(0, ({args[1]}) - ({args[0]})) }}, (_, _i) => ({args[0]}) + _i)"
            raise BError("E_BACKEND", f"JS backend does not support core op: {data}")
        if op == "builtin_from_json":
            return _js_guard(f"_b_b_from_json({self.expr(ch[0])})", e.typ)
        if op == "list":
            return "[" + ", ".join(self.expr(c) for c in ch) + "]"
        if op == "dict":
            items = ", ".join(f"[{self.expr(ch[i])}]: {self.expr(ch[i + 1])}" for i in range(0, len(ch), 2))
            return f"({{{items}}})"
        if op == "lookup":
            obj = self._fresh("obj")
            key = self._fresh("key")
            return f"((({obj}, {key}) => Object.prototype.hasOwnProperty.call({obj}, {key}) ? {obj}[{key}] : null)({self.expr(ch[0])}, {self.expr(ch[1])}))"
        if op == "attr":
            return f"({self.expr(ch[0])})[{json.dumps(data)}]"
        if op == "call":
            fn = self.expr(ch[0])
            args = ", ".join(self.expr(c) for c in ch[1:])
            return f"({fn})({args})"
        if op == "guard":
            return _js_guard(self.expr(ch[0]), e.typ)
        if op == "conditional":
            return f"(({self.expr(ch[0])}) ? ({self.expr(ch[1])}) : ({self.expr(ch[2])}))"
        if op == "coalesce":
            tmp = self._fresh("coal")
            return f"((({tmp}) => ({tmp} !== null && {tmp} !== undefined ? {tmp} : ({self.expr(ch[1])})))({self.expr(ch[0])}))"
        if op == "add":
            return f"_b_add({self.expr(ch[0])}, {self.expr(ch[1])})"
        if op == "sub":
            return f"(({self.expr(ch[0])}) - ({self.expr(ch[1])}))"
        if op == "mul":
            return f"(({self.expr(ch[0])}) * ({self.expr(ch[1])}))"
        if op == "div":
            return f"_b_div({self.expr(ch[0])}, {self.expr(ch[1])})"
        if op == "mod":
            return f"_b_mod({self.expr(ch[0])}, {self.expr(ch[1])})"
        if op == "cmp":
            a, b = self.expr(ch[0]), self.expr(ch[1])
            if data == "==":
                return f"_b_eq({a}, {b})"
            if data == "!=":
                return f"(!_b_eq({a}, {b}))"
            return f"(_b_cmp({a}, {b}) {data} 0)"
        if op == "and":
            return f"(({self.expr(ch[0])}) && ({self.expr(ch[1])}))"
        if op == "or":
            return f"(({self.expr(ch[0])}) || ({self.expr(ch[1])}))"
        if op == "not":
            return f"(!({self.expr(ch[0])}))"
        if op == "neg":
            return f"(-({self.expr(ch[0])}))"
        if op == "summarize":
            return self._summarize(e)
        if op == "history_count":
            return self._history_count(e)
        raise BError("E_BACKEND", f"JS backend does not support BIR op: {op}")

    def _summarize(self, e: ExprIR) -> str:
        binder = _js_name(e.data["binder"])
        src = self._fresh("src")
        lines = [f"const {src} = ({self.expr(e.operands[0])}).slice();"]
        loop_lines = []
        result_entries = []
        for idx, (label, reducer, val_idx, guard_idx, default) in enumerate(e.data["fields"]):
            acc = f"_b_acc_{idx}"
            if reducer == "count" and guard_idx is None:
                result_entries.append(f"{json.dumps(label)}: {src}.length")
                continue
            if reducer in ("count", "sum"):
                lines.append(f"let {acc} = 0;")
                term = "1" if reducer == "count" else self.expr(e.operands[val_idx])
                upd = f"{acc} += ({term});"
                result_entries.append(f"{json.dumps(label)}: {acc}")
            elif reducer in ("min", "max"):
                lines.append(f"let {acc} = null;")
                cand = self._fresh("cand")
                cmp_op = "<" if reducer == "min" else ">"
                upd = f"const {cand} = ({self.expr(e.operands[val_idx])}); if ({acc} === null || {cand} {cmp_op} {acc}) {acc} = {cand};"
                result_entries.append(f"{json.dumps(label)}: ({acc} === null ? {json.dumps(default)} : {acc})")
            else:
                raise BError("E_BACKEND", f"Unknown reducer {reducer}")
            if guard_idx is None:
                loop_lines.append(upd)
            else:
                loop_lines.append(f"if ({self.expr(e.operands[guard_idx])}) {{ {upd} }}")
        if loop_lines:
            lines.append(f"for (const {binder} of {src}) {{ " + " ".join(loop_lines) + " }")
        lines.append("return {" + ", ".join(result_entries) + "};")
        return "(() => { " + " ".join(lines) + " })()"

    def _history_count(self, e: ExprIR) -> str:
        src = self._fresh("src")
        hits = self._fresh("hits")
        past = _js_name(e.data["past"])
        cur = _js_name(e.data["current"])
        mode = e.data["mode"]
        pred = self.expr(e.operands[1])
        if mode == "adjacent":
            return (
                f"(() => {{ const {src} = {self.expr(e.operands[0])}; let {hits} = 0; "
                f"for (let _i = 1; _i < {src}.length; _i++) {{ const {past} = {src}[_i - 1]; const {cur} = {src}[_i]; "
                f"if ({pred}) {hits}++; }} return {hits}; }})()"
            )
        return (
            f"(() => {{ const {src} = {self.expr(e.operands[0])}; let {hits} = 0; "
            f"for (let _i = 1; _i < {src}.length; _i++) {{ const {cur} = {src}[_i]; "
            f"for (let _j = 0; _j < _i; _j++) {{ const {past} = {src}[_j]; if ({pred}) {{ {hits}++; break; }} }} }} "
            f"return {hits}; }})()"
        )

    def lower(self, program: ProgramIR) -> str:
        records = [[r.name, [[name, _descriptor(t)] for name, t in r.fields]] for r in program.records]
        lines = [_JS_RUNTIME, _JS_TEXT_NUMBERS, f"const _b_records = new Map({json.dumps(records)});"]
        for s in program.statements:
            if s.op in ("permit", "foreign", "unit", "currency", "record", "probe", "expect",
                        "enum", "style", "state", "action", "view", "import_b"):
                continue
            if s.op == "import":
                if s.backend != "js":
                    raise BError("E_BACKEND", f"JS backend supports pure B and js: imports directly (got {s.backend}:)")
                lines.append(f"const {_js_name(s.name)} = require({json.dumps(s.target)});")
            elif s.op == "let":
                lines.append(f"const {_js_name(s.name)} = {self.expr(s.expr)};")
            elif s.op == "fn":
                params = ", ".join(_js_name(n) for n, _ in s.params)
                fn_lines = [f"function {_js_name(s.name)}({params}) {{"]
                for name, typ in s.params:
                    param = _js_name(name)
                    fn_lines.append(f"  {param} = {_js_guard(param, typ)};")
                if s.requires is not None:
                    fn_lines.append(f"  _b_assert({self.expr(s.requires)}, {json.dumps(f'Precondition of {s.name} failed')});")
                fn_lines.append(f"  const _b_result = {_js_guard(self.expr(s.expr), s.typ)};")
                if s.ensures is not None:
                    fn_lines.append("  { const result = _b_result;")
                    fn_lines.append(f"  _b_assert({self.expr(s.ensures)}, {json.dumps(f'Postcondition of {s.name} failed')});")
                    fn_lines.append("  }")
                fn_lines.append("  return _b_result;")
                fn_lines.append("}")
                lines.append("\n".join(fn_lines))
            elif s.op == "print":
                lines.append(f"_b_print({self.expr(s.expr)});")
            elif s.op == "assert":
                lines.append(f"_b_assert({self.expr(s.expr)}, 'B assertion failed');")
            else:
                raise BError("E_BACKEND", f"JS backend does not support statement: {s.op}")
        return "\n".join(lines) + "\n"
