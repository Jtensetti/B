"""Opt-in BigInt lowering for the isolated 0.39-preview edition worker.

Reuse checked expressions and the edition's display rules. Rewrite only the
trusted runtime prelude, never generated application source or user strings.
"""
import json

from b_lang.lowering_js import JavaScriptLowerer, _JS_RUNTIME, _JS_TEXT_NUMBERS, _js_name
from b_lang.types import BError


def _replace(source, marker, replacement):
    if source.count(marker) != 1:
        raise BError("E_EDITION", "Incompatible JavaScript preview runtime")
    return source.replace(marker, replacement)


def _between(source, start, end, replacement):
    if source.count(start) != 1 or source.count(end) != 1 or source.index(end) <= source.index(start):
        raise BError("E_EDITION", f"Incompatible JavaScript preview functions {start} and {end}")
    return source[:source.index(start)] + replacement + source[source.index(end):]


def _runtime():
    js = _JS_RUNTIME + "\n" + _JS_TEXT_NUMBERS
    js = _replace(js, "if (a === b) return true;", """if (a === b) return true;
  // Compare without first narrowing the integer to double.
  if (typeof a === 'bigint' && typeof b === 'number') return Number.isInteger(b) && a === BigInt(b);
  if (typeof b === 'bigint' && typeof a === 'number') return Number.isInteger(a) && BigInt(a) === b;""")
    js = _replace(js, "if (typeof x === 'number') {", """if (typeof x === 'bigint') return String(x);
  if (typeof x === 'number') {""")
    # This target preserves both numeric kinds even in an untyped collection
    # or a coalesced field whose display descriptor was erased.
    js = _replace(js, "(kind === 'Float' || !Number.isInteger(x))", "(kind !== 'Int')")
    # BigInt and Number retain the runtime kind even across mixed clamps
    # and dynamic input. Top-level text and booleans are not quoted, and
    # only spell (not spell_value) uses the lowercase missing-value token.
    js = _between(js, "function _b_b_to_text(", "function _b_b_to_float(", """
function _b_b_to_text(x, core = false) {
  if (x === null && !core) return 'none';
  if (typeof x === 'string' || typeof x === 'boolean') return String(x);
  return _b_render(x, null, false);
}
""")
    js = _replace(js, "if ((name === 'Int' && Number.isSafeInteger(value)) ||",
                  """if (name === 'Float' && typeof value === 'bigint') return _b_b_to_float(value);
  if ((name === 'Int' && typeof value === 'bigint') ||""")
    js = _between(js, "  const value = Number(s);\n  if (!Number.isSafeInteger(value))", "function _b_parse_float(", """  return BigInt(s);
}
""")
    # Keep the edition's Unicode surrogate validation. Reconstruct integer
    # tokens from their original digits, including those outside Number range.
    js = _between(js, "  const decoded = _b_ordered_json(text);", "function _b_b_str_contains(", """
  return _b_ordered_json(text, (value, context) => {
    if (!context || typeof context.source !== 'string')
      throw new Error('js-exact needs JSON.parse source access');
    if (!/[.eE]/.test(context.source)) return BigInt(context.source);
    if (!Number.isFinite(value)) throw new Error('Non-finite Float');
    return value;
  });
}
""")
    js = _between(js, "function _b_round_int_places(", "function _b_b_round_away(", """
// Exact nearest-even division of non-negative integers.
function _b_nearest(a, b) {
  const q = a / b, twice = 2n * (a % b);
  return twice > b || (twice === b && (q & 1n)) ? q + 1n : q;
}
// Round the exact ratio once, including subnormals. Converting either
// operand to Number first can yield the wrong last bit or two infinities.
function _b_exact_quotient(a, b) {
  if (b === 0n) throw new RangeError('ZeroDivisionError');
  const negative = (a < 0n) !== (b < 0n);
  if (a === 0n) return negative ? -0 : 0;
  if (a < 0n) a = -a;
  if (b < 0n) b = -b;
  let exponent = a.toString(2).length - b.toString(2).length;
  if (exponent >= 0 ? a < (b << BigInt(exponent)) : (a << BigInt(-exponent)) < b) --exponent;
  if (exponent > 1023) throw new RangeError('Float overflow');
  const shift = Math.max(exponent - 52, -1074);
  const n = shift >= 0 ? _b_nearest(a, b << BigInt(shift)) : _b_nearest(a << BigInt(-shift), b);
  const result = Number(n) * 2 ** shift;
  if (!Number.isFinite(result)) throw new RangeError('Float overflow');
  return negative ? -result : result;
}
function _b_exact_round_float(x, d) {
  if (typeof x === 'bigint') return _b_round_int_places(x, d);
  if (!Number.isFinite(x)) throw new RangeError('Non-finite Float');
  if (x === 0 || d > 350n) return x;
  if (d < -350n) return x < 0 ? -0 : 0;
  const bits = new DataView(new ArrayBuffer(8));
  bits.setFloat64(0, x);
  const word = bits.getBigUint64(0), e = (word >> 52n) & 2047n;
  const fraction = word & 0xfffffffffffffn;
  let a = e === 0n ? fraction : fraction + (1n << 52n), b = 1n;
  const shift = e === 0n ? -1074n : e - 1075n;
  if (shift < 0n) b <<= -shift; else a <<= shift;
  const scale = 10n ** (d < 0n ? -d : d);
  const result = d < 0n ? _b_exact_quotient(_b_nearest(a, b * scale) * scale, 1n)
                        : _b_exact_quotient(_b_nearest(a * scale, b), scale);
  return x < 0 ? -result : result;
}
function _b_round_int_places(x, d) {
  if (d >= 0n) return x;
  const abs = x < 0n ? -x : x;
  if (-d > BigInt(String(abs).length)) return 0n;
  const scale = 10n ** (-d), q = _b_nearest(abs, scale);
  return (x < 0n ? -q : q) * scale;
}
""")
    js = _between(js, "function _b_div_operands(", "function _b_b_round_even_preview(", "")
    js = _between(js, "function _b_b_div_euclid(", "function _b_b_scalar(", """
function _b_b_div_euclid(a, b) {
  const q = a / b;
  return a % b < 0n ? q + (b < 0n ? 1n : -1n) : q;
}
function _b_b_rem_euclid(a, b) {
  const r = a % b;
  return r < 0n ? r + (b < 0n ? -b : b) : r;
}
function _b_b_rem_trunc(a, b) { return a % b; }
function _b_checked_int(x) {
  if (typeof x === 'bigint') return x;
  if (!Number.isInteger(x)) throw new Error('Expected finite integral value');
  return BigInt(x);
}
function _b_int_total(xs) { return xs.reduce((a, b) => a + b, 0n); }
function _b_int_arithmetic(op, a, b) {
  if (op === 'add') return a + b;
  if (op === 'sub') return a - b;
  if (op === 'mul') return a * b;
  const r = a % b;
  return r !== 0n && (r < 0n) !== (b < 0n) ? r + b : r;
}
// A mixed clamp or dynamic field can have static Float type and still
// return an Int. Dispatch on the actual operands before narrowing anything.
function _b_number_arithmetic(op, a, b) {
  if (typeof a === 'bigint' && typeof b === 'bigint') {
    return op === 'div' ? _b_exact_quotient(a, b) : _b_int_arithmetic(op, a, b);
  }
  const x = _b_b_to_float(a), y = _b_b_to_float(b);
  if (op === 'div') return _b_div(x, y);
  if (op === 'mod') return _b_mod(x, y);
  return op === 'add' ? x + y : op === 'sub' ? x - y : x * y;
}
function _b_integer_result(x, conversion) {
  return typeof x === 'bigint' ? x : _b_checked_int(conversion(x));
}
// total starts with Int zero, unlike a declared Float summary. Retain
// the exact prefix up to the first Float, then compensate cancellation.
function _b_numeric_total(xs) {
  let hi = 0n, lo = 0;
  for (const value of xs) {
    if (typeof hi === 'bigint') {
      if (typeof value === 'bigint') { hi += value; continue; }
      hi = _b_b_to_float(hi);
    }
    const x = _b_b_to_float(value), next = hi + x;
    lo += Math.abs(hi) >= Math.abs(x) ? (hi - next) + x : (x - next) + hi;
    hi = next;
  }
  return lo && Number.isFinite(lo) ? hi + lo : hi;
}
function _b_exact_steps(start, stop) {
  if (stop === undefined) { stop = start; start = 0n; }
  if (stop <= start) return [];
  if (stop - start > 0xffffffffn) throw new RangeError('Range exceeds JavaScript array limit');
  return Array.from({length: Number(stop - start)}, (_, i) => start + BigInt(i));
}
function _b_exact_index(xs, pos) {
  const size = BigInt(xs.length);
  const i = pos < 0n ? size + pos : pos;
  return i >= 0n && i < size ? xs[Number(i)] : null;
}
""")
    return js


class ExactJS(JavaScriptLowerer):
    def lower(self, program):
        for stmt in program.statements:
            if stmt.op in {"import", "foreign", "state", "style", "action", "view"}:
                raise BError("E_BACKEND", "js-exact supports pure Bee programs only")
        source = super().lower(program)
        prelude = _JS_RUNTIME + "\n" + _JS_TEXT_NUMBERS
        if not source.startswith(prelude):
            raise BError("E_EDITION", "Missing JavaScript preview prelude")
        return _runtime() + source[len(prelude):]

    def expr(self, e):
        op, ch, name = e.op, e.operands, e.data
        if op == "literal" and type(name) is int:
            return f"({name}n)"
        if op == "index":
            return f"_b_exact_index({self.expr(ch[0])}, {self.expr(ch[1])})"
        if op == "history_count":
            return f"BigInt({super().expr(e)})"
        if op in ("core", "builtin"):
            if name == "text":
                return f"_b_b_to_text({self.expr(ch[0])}, true)"
            if name == "range":
                return "_b_exact_steps(" + ", ".join(map(self.expr, ch)) + ")"
            if name == "len":
                return f"BigInt({super().expr(e)})"
            if name == "stdin_bytes":
                return f"{super().expr(e)}.map(x => BigInt(x))"
            if name == "abs":
                return f"((x => typeof x === 'bigint' ? (x < 0n ? -x : x) : Math.abs(x))({self.expr(ch[0])}))"
            if name == "sum" and e.typ.name == "Float":
                return f"_b_numeric_total({self.expr(ch[0])})"
            if name == "to_fixed":
                return f"_b_b_to_fixed({self.expr(ch[0])}, Number({self.expr(ch[1])}))"
            if name == "round" and len(ch) == 2 and e.typ.name == "Float":
                return f"_b_exact_round_float({self.expr(ch[0])}, {self.expr(ch[1])})"
            if len(ch) == 1 and ch[0].typ.name in {"Float", "Int"}:
                conversion = {
                    "ceil": "Math.ceil", "floor": "Math.floor", "to_int": "Math.trunc",
                    "round": "_b_b_round_even", "round_even_preview": "_b_b_round_even",
                    "round_away_preview": "_b_b_round_away_preview",
                }.get(name)
                if conversion:
                    if ch[0].typ.name == "Int":
                        return self.expr(ch[0])
                    return f"_b_integer_result({self.expr(ch[0])}, {conversion})"
        if op in {"add", "sub", "mul", "div", "mod"} and e.typ.name == "Float":
            return f"_b_number_arithmetic({json.dumps(op)}, {self.expr(ch[0])}, {self.expr(ch[1])})"
        return super().expr(e)

    def _summarize(self, e):
        binder = _js_name(e.data["binder"])
        src = self._fresh("source")
        setup = [f"const {src} = {self.expr(e.operands[0])};"]
        body, fields = [], []
        for label, reducer, val, guard, default in e.data["fields"]:
            acc = self._fresh("acc")
            term = self.expr(e.operands[val]) if val is not None else "1n"
            if reducer in {"count", "sum"}:
                zero = "0n" if val is None or e.operands[val].typ.name == "Int" else "0"
                setup.append(f"let {acc} = {zero};")
                if zero == "0":
                    term = f"_b_b_to_float({term})"
                step = f"{acc} += {term};"
                result = acc
            elif reducer in {"min", "max"}:
                setup.append(f"let {acc} = null;")
                x = self._fresh("item")
                step = (f"const {x} = {term}; "
                        f"{acc} = {acc} === null ? {x} : _b_b_{reducer}({acc}, {x});")
                fallback = f"{default}n" if type(default) is int else json.dumps(default)
                result = f"({acc} === null ? {fallback} : {acc})"
            else:
                raise BError("E_BACKEND", f"Unsupported reducer {reducer}")
            fields.append(f"[{json.dumps(label)}]: {result}")
            body.append(step if guard is None else f"if ({self.expr(e.operands[guard])}) {{ {step} }}")
        return ("(() => { " + " ".join(setup) + f" for (const {binder} of {src}) {{ " +
                " ".join(body) + " } return {" + ", ".join(fields) + "}; })()")
