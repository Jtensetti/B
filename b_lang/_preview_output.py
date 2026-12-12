"""Rendering shared by Preview JavaScript and web exports.

Typed JSON is text. It uses the same separators as the Bee reader. Dynamic
write_json remains compact. Displaying a value uses Bee's spellings
for missing values, booleans and strings inside a collection.
"""

FORMAT = rb"""
// A dynamic key can select different numeric types under one joined type.
// Keep the original descriptor off the object so JSON and equality see only data.
const _b_shapes = new WeakMap();
function _b_shaped(value, type) {
  _b_shapes.set(value, type);
  return value;
}
function _b_field_shape(object, name, fallback) {
  const shape = _b_shapes.get(object);
  const field = shape && shape.slice(1).find(pair => pair[0] === name);
  return field ? field[1] : fallback;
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
    if (Object.is(x, -0) && kind !== 'Int') return '-0.0';
    if (Number.isFinite(x) && (kind === 'Float' || !Number.isInteger(x))) {
      const magnitude = Math.abs(x);
      if (magnitude >= 1e16 || (magnitude !== 0 && magnitude < 1e-4))
        return x.toExponential().replace(/e-([0-9])$/, 'e-0$1');
      if (Number.isInteger(x)) return String(x) + '.0';
    }
    return JSON.stringify(x);
  }
  if (Array.isArray(x)) {
    const element = kind === 'List' ? type[1] : null;
    return '[' + x.map(v => _b_render(v, element, json)).join(', ') + ']';
  }
  const fields = kind === 'Record' ? type.slice(1) : _b_records.get(kind);
  const byName = fields && new Map(fields);
  return '{' + Object.entries(x).map(([k, v]) => {
    const t = kind === 'Dict' ? type[2] : byName && byName.get(k);
    return (json ? JSON.stringify(k) : _b_quoted(k)) + ': ' + _b_render(v, t, json);
  }).join(', ') + '}';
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
    if web:
        edit(b"        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS]", b"""        from .lowering_js import _descriptor
        records = [[r.name, [[name, _descriptor(t)] for name, t in r.fields]] for r in program.records]
        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS, f"const _b_records = new Map({json.dumps(records)});"]""")
        # Web emits functions before values. Reserve each lexical tag
        # first, then assign it alongside the value at every recomputation.
        edit(b'        css = _emit_style_css(program.styles)', b"""        self._selected = {}
        for s in program.statements:
            if s.op != "let":
                continue
            if self._mixed_clamp(s.expr):
                self._selected[s.name] = self._fresh("selected")
            elif s.expr.op == "name" and s.expr.data in self._selected:
                self._selected[s.name] = self._selected[s.expr.data]
        css = _emit_style_css(program.styles)""")
        edit(b'            js_lines.append(f"const {_js_name(s.name)} = {self.expr(s.expr)};")', b"""            if self._mixed_clamp(s.expr):
                js_lines.append(f"const [{_js_name(s.name)}, {self._selected[s.name]}] = {self._selected_pair(s.expr)};")
            else:
                js_lines.append(f"const {_js_name(s.name)} = {self.expr(s.expr)};")""")
        edit(b'            js_lines.append(f"let {_js_name(s.name)};")', b"""            js_lines.append(f"let {_js_name(s.name)};")
            if self._mixed_clamp(s.expr):
                js_lines.append(f"let {self._selected[s.name]};")""")
        edit(b'            recomp_lines.append(f"  {_js_name(s.name)} = {self.expr(s.expr)};")', b"""            if self._mixed_clamp(s.expr):
                recomp_lines.append(f"  [{_js_name(s.name)}, {self._selected[s.name]}] = {self._selected_pair(s.expr)};")
            else:
                recomp_lines.append(f"  {_js_name(s.name)} = {self.expr(s.expr)};")""")
    else:
        edit(b'            return f"({{{pairs}}})"\n        if op == "field":',
             b'            return f"_b_shaped(({{{pairs}}}), {json.dumps(_descriptor(e.typ))})"\n        if op == "field":')
        # WebLowerer inherits this expression method. Number alone loses
        # integral Float spellings and the sign of zero. A mixed clamp
        # returns the selected operand unchanged, including its type.
        edit(b'    def expr(self, e: ExprIR) -> str:', b"""    def _number_type(self, value):
        if (value.op == "name" and value.data in getattr(self, "_selected", {})
                and value.data not in getattr(self, "_locals", ())):
            return self._selected[value.data]
        if self._web_target:
            return json.dumps(_descriptor(value.typ))
        return _output_descriptor(value)

    @staticmethod
    def _mixed_clamp(value):
        return value.op == "builtin" and value.data == "clamp" and value.typ == FLOAT

    def _selected_pair(self, value):
        # Keep each operand and descriptor together all the way through
        # nested selections. Evaluate each expression once in source order.
        if not self._mixed_clamp(value):
            return f"[{self.expr(value)}, {self._number_type(value)}]"
        args = ", ".join(self._selected_pair(c) for c in value.operands)
        return f"((x,l,h) => x[0] < l[0] ? l : x[0] > h[0] ? h : x)({args})"

    def expr(self, e: ExprIR) -> str:
        if ((e.op == "builtin" and e.data == "to_text") or
                (e.op == "core" and e.data == "text")) and e.operands[0].typ == FLOAT:
            value = e.operands[0]
            if self._mixed_clamp(value):
                return f"((p) => _b_render(p[0],p[1],false))({self._selected_pair(value)})"
            return f"_b_render({self.expr(value)}, {self._number_type(value)}, false)"
        if e.op == "let_expr" and e.data in getattr(self, "_selected", {}):
            # A local binding can shadow a top-level result.
            arg = self.expr(e.operands[0])
            old = self._selected.pop(e.data)
            try:
                body = self.expr(e.operands[1])
            finally:
                self._selected[e.data] = old
            return f"((({_js_name(e.data)}) => ({body}))({arg}))"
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
                if self._mixed_clamp(e):
                    pair = self._selected_pair(e)
                    if s.op == "print":
                        lines.append(f"((p) => _b_print(p[0],p[1]))({pair});")
                    else:
                        tag = self._fresh("selected")
                        lines.append(f"const [{_js_name(s.name)}, {tag}] = {pair};")
                        self._selected[s.name] = display_types[s.name] = tag
                    continue
                if s.op == "let":
                    if e.op == "name" and e.data in self._selected:
                        self._selected[s.name] = self._selected[e.data]
                    display_types[s.name] = descriptor
""")
        edit(b'                lines.append(f"_b_print({self.expr(s.expr)});")',
             b'                lines.append(f"_b_print({self.expr(e)}, {descriptor});")')
    return source
