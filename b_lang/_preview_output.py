"""Rendering shared by Preview JavaScript and web exports.

Typed JSON is text. It uses the same separators as the Bee reader. Dynamic
write_json remains compact. Displaying a value uses Bee's spellings
for missing values, booleans and strings inside a collection.
"""

FORMAT = rb"""
// JS enumerates array-index property names first. Bee dictionaries retain
// insertion order, including for "0", "1", etc. Keep ordinary data objects
// at foreign boundaries and store their Bee order separately.
const _b_order = new WeakMap();
function _b_dict(entries) {
  const values = new Map(entries);
  const object = Object.fromEntries(values);
  _b_order.set(object, Array.from(values.keys()));
  return object;
}
function _b_keys(x) { return _b_order.get(x)?.slice() ?? Object.keys(x); }
function _b_values(x) { return _b_keys(x).map(k => x[k]); }
function _b_entries(x) { return _b_keys(x).map(k => [k, x[k]]); }
// A dynamic key can select different numeric types under one joined type.
// Keep the original descriptor off the object so JSON and equality see only data.
const _b_shapes = new WeakMap();
function _b_shaped(value, type) {
  _b_shapes.set(value, new Map(type.slice(1)));
  return value;
}
function _b_selected_collection(entries, list) {
  // Retain descriptors off the value, including the last occurrence of
  // a duplicate dictionary key. No user key becomes a prototype setter.
  const value = list ? entries.map(([, p]) => p[0])
                     : _b_dict(entries.map(([k, p]) => [k, p[0]]));
  _b_shapes.set(value, new Map(entries.map(([k, p]) => [k, p[1]])));
  return value;
}
function _b_field_shape(object, name, fallback) {
  return _b_shapes.get(object)?.get(name) ?? fallback;
}
function _b_selected_number(op, [x, left], [y, right]) {
  const ints = left[0] === 'Int' && right[0] === 'Int';
  if (op === 'round') {
    const n = ints ? _b_checked_int(Number(_b_exact_round_int(BigInt(x), BigInt(y))))
                   : _b_exact_round_float(x, BigInt(y));
    return [n, left];
  }
  if (ints) return [_b_int_arithmetic(op, x, y), ['Int']];
  const result = op === 'mod' ? _b_mod(x, y)
               : op === 'add' ? x + y : op === 'sub' ? x - y : x * y;
  return [result, ['Float']];
}
function _b_selected_total(xs) {
  const shape = _b_shapes.get(xs);
  if (!xs.length || (shape && xs.every((_, i) => shape.get(i)?.[0] === 'Int')))
    return [_b_int_total(xs), ['Int']];
  let hi = 0, lo = 0;
  for (const x of xs) {
    const next = hi + x;
    lo += Math.abs(hi) >= Math.abs(x) ? (hi - next) + x : (x - next) + hi;
    hi = next;
  }
  return [lo && Number.isFinite(lo) ? hi + lo : hi, ['Float']];
}
function _b_selected_lookup(xs, key) {
  if (Array.isArray(xs) && key < 0) key += xs.length;
  return Object.hasOwn(xs, key) ? [xs[key], _b_field_shape(xs, key, ['Float'])] : [null, null];
}
function _b_quoted(text) {
  const quote = text.includes("'") && !text.includes('"') ? '"' : "'";
  let out = quote;
  for (const ch of text) {
    if (ch === quote || ch === '\\') out += '\\' + ch;
    else if (ch === '\n') out += '\\n';
    else if (ch === '\r') out += '\\r';
    else if (ch === '\t') out += '\\t';
    else if (ch !== ' ' && /[\p{C}\p{Z}]/u.test(ch)) {
      const n = ch.codePointAt(0);
      const width = n < 256 ? 2 : n < 65536 ? 4 : 8;
      out += (width === 2 ? '\\x' : width === 4 ? '\\u' : '\\U') + n.toString(16).padStart(width, '0');
    } else out += ch;
  }
  return out + quote;
}
function _b_render(x, type, json) {
  while (type && type[0] === 'Option') type = type[1];
  const kind = type && type[0];
  if (x === null) return json ? 'null' : 'None';
  if (typeof x === 'boolean') return json ? String(x) : x ? 'True' : 'False';
  if (typeof x === 'string') return json ? JSON.stringify(x) : _b_quoted(x);
  if (typeof x === 'number') {
    if (json === 'compact' && !Number.isFinite(x)) throw new Error('Non-finite Float');
    if (Object.is(x, -0) && kind !== 'Int') return '-0.0';
    if (Number.isFinite(x) && (kind === 'Float' || !Number.isInteger(x))) {
      const magnitude = Math.abs(x);
      if (magnitude >= 1e16 || (magnitude !== 0 && magnitude < 1e-4))
        return x.toExponential().replace(/e-([0-9])$/, 'e-0$1');
      if (Number.isInteger(x)) return String(x) + '.0';
    }
    return JSON.stringify(x);
  }
  const comma = json === 'compact' ? ',' : ', ';
  const colon = json === 'compact' ? ':' : ': ';
  const shape = _b_shapes.get(x);
  if (Array.isArray(x)) {
    const element = kind === 'List' ? type[1] : null;
    return '[' + x.map((v, i) => _b_render(v, shape?.get(i) ?? element, json)).join(comma) + ']';
  }
  const fields = kind === 'Record' ? type.slice(1) : _b_records.get(kind);
  const byName = fields && new Map(fields);
  return '{' + _b_entries(x).map(([k, v]) => {
    const t = kind === 'Dict' ? type[2] : byName && byName.get(k);
    return (json ? JSON.stringify(k) : _b_quoted(k)) + colon + _b_render(v, shape?.get(k) ?? t, json);
  }).join(comma) + '}';
}
"""


def render_source(source, web, error):
    """Apply only to the temporary copy of the archived lowerers."""
    def edit(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise error("E_EDITION", "Invalid Preview output hook")
        source = source.replace(old, new, 1)

    start = b'function _b_b_json_encode(x) {'
    edit(start, FORMAT.replace(b"\\", b"\\\\") + start)
    edit(b'Object.entries({src_v})', b'_b_entries({src_v})')
    edit(b'Object.keys({src_v})', b'_b_keys({src_v})')
    # A dictionary comprehension evaluates keys and values once in order.
    # Array entries also avoid the inherited __proto__ setter on plain objects.
    key = b"{key_js}" if web else b"{self.expr(key_expr)}"
    value = b"{val_js}" if web else b"{self.expr(val_expr)}"
    edit(b'step = f"{out_v}[' + key + b'] = ' + value + b';"\n                init = "{}"',
         b'step = f"{out_v}.push([' + key + b', ' + value + b']);"\n                init = "[]"')
    edit(b'            return f"(() => {{ const {src_v} = {src_js};',
         b'            result = f"_b_dict({out_v})" if shape == "dict" else out_v\n'
         b'            return f"(() => {{ const {src_v} = {src_js};')
    edit(b'{step} }} return {out_v};', b'{step} }} return {result};')
    if web:
        edit(b"        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS]", b"""        from .lowering_js import _descriptor
        records = [[r.name, [[name, _descriptor(t)] for name, t in r.fields]] for r in program.records]
        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS, f"const _b_records = new Map({json.dumps(records)});"]""")
        # Web must use the same local selection path as JavaScript.
        edit(b"""        if op == "let_expr":
            b = _js_name(data)
            val_js = self.expr(ch[0])
            prev = set(self._locals)
            self._locals.add(data)
            body_js = self.expr(ch[1])
            self._locals = prev
            return f"((({b}) => ({body_js}))({val_js}))"
""", b"")
        # Web emits functions before values. Reserve each lexical tag
        # first, then assign it alongside the value at every recomputation.
        edit(b'        css = _emit_style_css(program.styles)', b"""        self._selected = {}
        for s in program.statements:
            if s.op != "let":
                continue
            if self._selected_result(s.expr):
                self._selected[s.name] = self._fresh("selected")
        css = _emit_style_css(program.styles)""")
        edit(b'            js_lines.append(f"const {_js_name(s.name)} = {self.expr(s.expr)};")', b"""            if self._selected_result(s.expr):
                js_lines.append(f"const [{_js_name(s.name)}, {self._selected[s.name]}] = {self._selected_pair(s.expr)};")
            else:
                js_lines.append(f"const {_js_name(s.name)} = {self.expr(s.expr)};")""")
        edit(b'            js_lines.append(f"let {_js_name(s.name)};")', b"""            js_lines.append(f"let {_js_name(s.name)};")
            if self._selected_result(s.expr):
                js_lines.append(f"let {self._selected[s.name]};")""")
        edit(b'            recomp_lines.append(f"  {_js_name(s.name)} = {self.expr(s.expr)};")', b"""            if self._selected_result(s.expr):
                recomp_lines.append(f"  [{_js_name(s.name)}, {self._selected[s.name]}] = {self._selected_pair(s.expr)};")
            else:
                recomp_lines.append(f"  {_js_name(s.name)} = {self.expr(s.expr)};")""")
    else:
        edit(b'Object.fromEntries(Object.entries(value).map', b'_b_dict(_b_entries(value).map')
        edit(b'Object.keys({args[0]})', b'_b_keys({args[0]})')
        edit(b'Object.values({args[0]})', b'_b_values({args[0]})')
        edit(b'f"[{self.expr(ch[i])}]: {self.expr(ch[i + 1])}"',
             b'f"[{self.expr(ch[i])}, {self.expr(ch[i + 1])}]"')
        edit(b'return f"({{{items}}})"', b'return f"_b_dict([{items}])"')
        edit(b'            return f"({{{pairs}}})"\n        if op == "field":',
             b'            return f"_b_shaped(({{{pairs}}}), {json.dumps(_descriptor(e.typ))})"\n        if op == "field":')
        # WebLowerer inherits this expression method. Number alone loses
        # integral Float spellings and the sign of zero. A mixed clamp
        # returns the selected operand unchanged, including its type.
        edit(b'    def expr(self, e: ExprIR) -> str:', b"""    def _name_tag(self, value):
        if value.op != "name":
            return None
        if value.data in getattr(self, "_locals", ()):
            return getattr(self, "_local_tags", {}).get(value.data)
        return getattr(self, "_selected", {}).get(value.data)

    def _number_type(self, value):
        tag = self._name_tag(value)
        if tag is not None:
            return tag
        if self._web_target:
            return json.dumps(_descriptor(value.typ))
        return _output_descriptor(value)

    def _selected_result(self, value):
        return value.typ == FLOAT and (
            value.op in ("let_expr", "record_field", "add", "sub", "mul", "mod", "neg", "coalesce") or
            self._name_tag(value) is not None or
            (value.op == "core" and value.data in ("round", "sum")) or
            (value.op == "builtin" and value.data == "clamp"))

    def _selected_let(self, e, paired):
        # Evaluate the initializer in the enclosing scope. Both the local
        # and its descriptor must stop being visible at the end of the body.
        value, result = e.operands
        name = _js_name(e.data)
        locals_ = getattr(self, "_locals", set())
        tags = getattr(self, "_local_tags", {})
        if self._selected_result(value):
            tag = self._fresh("selected")
            arg = self._selected_pair(value)
            name = f"[{name}, {tag}]"
        else:
            tag = None
            arg = self.expr(value)
        self._locals = locals_ | {e.data}
        self._local_tags = {**tags, e.data: tag}
        try:
            body = self._selected_pair(result) if paired else self.expr(result)
        finally:
            self._locals, self._local_tags = locals_, tags
        return f"((({name}) => ({body}))({arg}))"

    def _selected_pair(self, value):
        # Keep each operand and descriptor together all the way through
        # nested selections. Evaluate each expression once in source order.
        if value.op == "name" or not self._selected_result(value):
            return f"[{self.expr(value)}, {self._number_type(value)}]"
        if value.op == "let_expr":
            return self._selected_let(value, True)
        if value.op == "record_field":
            key = json.dumps(value.data)
            owner = self.expr(value.operands[0])
            return f'((o) => [o[{key}], _b_field_shape(o, {key}, ["Float"])])({owner})'
        if value.op == "coalesce":
            earlier, later = value.operands
            if earlier.op in ("lookup", "index"):
                first = "_b_selected_lookup(" + ", ".join(map(self.expr, earlier.operands)) + ")"
            else:
                first = f'[{self.expr(earlier)}, ["Float"]]'
            tag = self._fresh("optional")
            return f"(({tag}) => {tag}[0] == null ? {self._selected_pair(later)} : {tag})({first})"
        if value.op == "neg":
            return f"((p) => [-p[0], p[1]])({self._selected_pair(value.operands[0])})"
        if value.op == "core" and value.data == "sum":
            return f"_b_selected_total({self.expr(value.operands[0])})"
        args = ", ".join(self._selected_pair(c) for c in value.operands)
        if value.op in ("add", "sub", "mul", "mod", "core"):
            op = value.data if value.op == "core" else value.op
            return f"_b_selected_number({json.dumps(op)}, {args})"
        return f"((x,l,h) => x[0] < l[0] ? l : x[0] > h[0] ? h : x)({args})"

    def expr(self, e: ExprIR) -> str:
        if e.op == "let_expr":
            return self._selected_let(e, False)
        if e.op in ("list", "dict", "record"):
            values = e.operands[1::2] if e.op == "dict" else e.operands
            if any(self._selected_result(v) for v in values):
                if e.op == "dict":
                    keys = map(self.expr, e.operands[::2])
                else:
                    keys = map(json.dumps, e.data if e.op == "record" else range(len(values)))
                items = ", ".join(f"[{k}, {self._selected_pair(v)}]" for k, v in zip(keys, values))
                return f"_b_selected_collection([{items}], {json.dumps(e.op == 'list')})"
        # Dynamic Any retains its own JSON encoder. Concrete numeric
        # operands share their selected type across all three renderings.
        if (e.op == "builtin" and e.data == "json_encode" and
                e.operands[0].typ.name in ("Float", "List", "Dict", "Record")):
            mode = "'compact'"
        elif e.op == "core" and e.data == "to_json" and e.operands[0].typ == FLOAT:
            mode = "true"
        elif ((e.op == "builtin" and e.data == "to_text") or
                (e.op == "core" and e.data == "text")) and e.operands[0].typ == FLOAT:
            mode = "false"
        else:
            mode = None
        if mode is not None:
            value = e.operands[0]
            if self._selected_result(value):
                return f"((p) => _b_render(p[0],p[1],{mode}))({self._selected_pair(value)})"
            return f"_b_render({self.expr(value)}, {self._number_type(value)}, {mode})"
""")
        edit(b'class JavaScriptLowerer:', b"""def _output_descriptor(e):
    default = json.dumps(_descriptor(e.typ))
    if e.op == "record_field" and e.operands[0].op == "name":
        # A plain local can safely be read here. Never evaluate an effectful
        # expression a second time to obtain its display type.
        owner = _js_name(e.operands[0].data)
        return f"_b_field_shape({owner}, {json.dumps(e.data)}, {default})"
    return default


class JavaScriptLowerer:""")
        edit(b'return f"JSON.stringify({args[0]})"',
             b'return f"_b_render({args[0]}, {_output_descriptor(ch[0])}, true)"')
        edit(b"""function _b_print(x) {
  if (x === null) console.log('None');
  else if (typeof x === 'boolean') console.log(x ? 'True' : 'False');
  else if (typeof x === 'string') console.log(x);
  else console.log(JSON.stringify(x));
}""", b"""function _b_print(x, type) {
  console.log(typeof x === 'string' ? x : _b_render(x, type, false));
}""")
        # A joined Float type alone cannot force .0, e.g. a mixed clamp can
        # return the unconverted Int operand. Keep explicit widening evidence.
        edit(b"        for s in program.statements:\n", b"""        display_types = {}
        self._selected = {}
        for s in program.statements:
            if s.op in ("let", "print"):
                e = s.expr
                descriptor = _output_descriptor(e)
                if e.op == "name":
                    descriptor = display_types.get(e.data, descriptor)
                elif e.typ == FLOAT and not (
                    e.op in ("guard", "literal", "div", "mod", "call") or
                    (e.op == "record_field" and e.operands[0].op == "name") or
                    (e.op == "let_expr" and e.operands[0].op == "guard" and
                     e.operands[1].op == "name" and e.operands[1].data == e.data) or
                    (e.op == "neg" and e.operands[0].op == "literal") or
                    (e.op == "builtin" and e.data in ("to_float", "to_float_preview", "contrast_ratio")) or
                    (e.op == "core" and e.data in ("min", "max")) or
                    (e.op == "coalesce" and e.operands[0].op == "guard")
                ):
                    descriptor = "null"
                if self._selected_result(e):
                    pair = self._selected_pair(e)
                    if s.op == "print":
                        lines.append(f"((p) => _b_print(p[0],p[1]))({pair});")
                    else:
                        tag = self._fresh("selected")
                        lines.append(f"const [{_js_name(s.name)}, {tag}] = {pair};")
                        self._selected[s.name] = display_types[s.name] = tag
                    continue
                if s.op == "let":
                    display_types[s.name] = descriptor
""")
        edit(b'                lines.append(f"_b_print({self.expr(s.expr)});")',
             b'                lines.append(f"_b_print({self.expr(e)}, {descriptor});")')
    return source
