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
function _b_entries(x) { return _b_keys(x).map(k => [k, x[k]]); }
function _b_iter(source, pairs) {
  if (Array.isArray(source)) {
    if (!pairs) return source;
  } else if (source !== null && typeof source === 'object' &&
             [Object.prototype, null].includes(Object.getPrototypeOf(source))) {
    return pairs ? _b_entries(source) : _b_keys(source);
  }
  throw new TypeError('Invalid iteration over Any');
}
function _b_reindexed(xs, keys) {
  const shape = _b_shapes.get(xs), values = keys.map(k => xs[k]);
  if (shape) _b_shapes.set(values, new Map(keys.map((k, i) => [i, shape.get(k)])));
  return values;
}
function _b_values(x) { return _b_reindexed(x, _b_keys(x)); }
function _b_concat(a, b) {
  const values = a.concat(b);
  const left = _b_shapes.get(a), right = _b_shapes.get(b);
  if (left || right) {
    // An untagged position inherits the list's declared element type.
    // The result owns its map even when both operands are the same list.
    const shape = new Map(left);
    if (right) for (const [i, t] of right) shape.set(a.length + i, t);
    _b_shapes.set(values, shape);
  }
  return values;
}
function _b_sorted(xs) {
  if (!_b_shapes.has(xs)) return xs.slice().sort(_b_cmp);
  const keys = Array.from(xs.keys()).sort((i, j) => _b_cmp(xs[i], xs[j]));
  return _b_reindexed(xs, keys);
}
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
function _b_base_kind(type) {
  while (type?.[0] === 'Option') type = type[1];
  return type?.[0];
}
function _b_guard_pair([value, kind], type) {
  // Integral Float tokens can already have been unwrapped at an earlier
  // Any boundary. A JS Number check alone would admit 1.0 where Int is required.
  if (typeof value === 'number' && _b_base_kind(kind) === 'Float' && _b_base_kind(type) === 'Int')
    throw new TypeError('Expected Int at B boundary');
  return _b_guard(value, type);
}
function _b_guard_field(owner, key, type) {
  const kind = _b_field_shape(owner, key, null);
  const result = _b_guard_pair([owner[key], kind], type);
  return [key, [result, _b_base_kind(type) === 'Any' ? kind ?? type : type]];
}
function _b_apply(fn, pairs) {
  return fn(...pairs.map(p => p[0]), pairs.map(p => p[1]));
}
function _b_selected_number(op, [x, left], [y, right]) {
  if (op === 'min' || op === 'max')
    return (op === 'min' ? x <= y : x >= y) ? [x, left] : [y, right];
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
  // Accumulate the Int prefix exactly and widen it once, at the first
  // Float. Compensating a rounded integer prefix would change its value.
  let i = 0, prefix = 0n;
  while (i < xs.length && shape?.get(i)?.[0] === 'Int') {
    prefix += BigInt(_b_checked_int(xs[i++]));
  }
  if (i === xs.length) return [_b_checked_int(Number(prefix)), ['Int']];
  let hi = Number(prefix), lo = 0;
  for (; i < xs.length; ++i) {
    const x = xs[i], next = hi + x;
    lo += Math.abs(hi) >= Math.abs(x) ? (hi - next) + x : (x - next) + hi;
    hi = next;
  }
  return [lo && Number.isFinite(lo) ? hi + lo : hi, ['Float']];
}
function _b_selected_lookup(xs, key, type) {
  if (Array.isArray(xs) && key < 0) key += xs.length;
  return Object.hasOwn(xs, key) ? [xs[key], _b_field_shape(xs, key, type)] : [null, type];
}
function _b_selected_extreme(xs, high) {
  // Retain the first position on ties. Equal Int and Float values have
  // distinct renderings, so searching for the value afterwards is lossy.
  let best = 0;
  for (let i = 1; i < xs.length; ++i) {
    const order = _b_cmp(xs[i], xs[best]);
    if (high ? order > 0 : order < 0) best = i;
  }
  return _b_selected_lookup(xs, best, ['Float']);
}
function _b_selected_text([x, type], core) {
  if (x === null && !core) return 'none';
  if (typeof x === 'string' || typeof x === 'boolean') return String(x);
  return _b_render(x, type, false);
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
    // The Any reader permits exactly representable wide integer tokens.
    // The shortest Number spelling can change their decimal digits or kind.
    if (Number.isInteger(x) && !Number.isSafeInteger(x)) return BigInt(x).toString();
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

    def edit_block(start, end, replacement, *, include_end=False):
        if source.count(start) != 1 or source.count(end) != 1 or source.index(start) >= source.index(end):
            raise error("E_EDITION", "Invalid Preview output block")
        stop = source.index(end) + (len(end) if include_end else 0)
        edit(source[source.index(start):stop], replacement)

    edit(b'return a.concat(b);', b'return _b_concat(a, b);')
    edit(b'function _b_record_with(rec, updates) { return Object.assign({}, rec, updates); }',
         b"""function _b_record_with(rec, entries) {
  // A record update preserves untouched field kinds. An assigned field
  // replaces both its value and its descriptor, without mutating the source.
  const shape = new Map(_b_shapes.get(rec));
  const updates = Object.fromEntries(entries.map(([k, [v, type]]) => {
    shape.set(k, type);
    return [k, v];
  }));
  const result = {...rec, ...updates};
  _b_shapes.set(result, shape);
  return result;
}""")
    start = b'function _b_b_json_encode(x) {'
    edit(start, FORMAT.replace(b"\\", b"\\\\") + start)
    # Both targets inherit the Preview constructor and lexical binding
    # methods. Remove the corresponding branches of the archived lowerers.
    if web:
        blocks = (("let_expr", "ui_node"), ("bind", "summarize"))
    else:
        blocks = (("let_expr", "record_field"), ("enum_make", "field"),
                  ("bind", "contains"), ("list", "lookup"))
    for op, following in blocks:
        start = f'        if op == "{op}":'.encode()
        end = f'        if op == "{following}":'.encode()
        edit_block(start, end, b"")
    lines = b"js_lines" if web else b"lines"
    start = b'                params = ", ".join(_js_name(n) for n, _ in s.params)'
    end = b'                ' + lines + br'.append("\n".join(fn_lines))'
    edit_block(start, end, b'                ' + lines + b'.append(self._function(s))', include_end=True)
    if web:
        edit(b"        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS]", b"""        from .lowering_js import _descriptor
        records = [[r.name, [[name, _descriptor(t)] for name, t in r.fields]] for r in program.records]
        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS, f"const _b_records = new Map({json.dumps(records)});"]""")
        # Web emits functions before values. Reserve each lexical tag
        # first, then assign it alongside the value at every recomputation.
        edit(b'        css = _emit_style_css(program.styles)', b"""        self._selected = {}
        self._dynamic = self._dynamic_functions(program)
        self._dynamic.update(a.name for a in program.actions
                             if any(self._base_type(t).name == "Any" for _, t in a.params))
        self._state_kinds = {v.name: self._fresh("state_kind") for v in program.state_vars
                             if self._base_type(v.typ).name == "Any"}
        self._selected.update(self._state_kinds)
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
        marker = b'        if op == "action_bind":\n'
        edit(marker, marker + b"""            if data in self._dynamic:
                pairs = ", ".join(map(self._selected_pair, ch))
                return f"(() => _b_apply(_act_{_js_name(data)}, [{pairs}]))"
""")
        start, end = b"        state_init_entries = []", b"        # Reactive top-level lets"
        edit_block(start, end, b"""        js_lines.append("const _state = Object.create(null);")
        for sv in program.state_vars:
            name = f"_state.{_js_name(sv.name)}"
            if sv.name in self._state_kinds:
                kind = self._state_kinds[sv.name]
                js_lines.append(f"let {kind};")
                js_lines.append(f"[{name}, {kind}] = {self._selected_pair(sv.init)};")
            else:
                js_lines.append(f"{name} = {self.expr(sv.init)};")

""")
        start, end = b"        for act in program.actions:", b"        # Mount & focus-preserving render loop"
        edit_block(start, end, b"        js_lines.extend(self._web_handlers(program))\n\n")
    else:
        edit(b'Object.fromEntries(Object.entries(value).map', b'_b_dict(_b_entries(value).map')
        edit(b'Object.keys({args[0]})', b'_b_keys({args[0]})')
        edit(b'Object.values({args[0]})', b'_b_values({args[0]})')
        edit(b'            pairs = ", ".join(f"{json.dumps(f)}: {self.expr(c)}" for f, c in zip(data, ch[1:]))\n'
             b'            return f"_b_record_with({self.expr(ch[0])}, {{{pairs}}})"',
             b'            pairs = ", ".join(f"[{json.dumps(f)}, {self._selected_pair(c)}]" for f, c in zip(data, ch[1:]))\n'
             b'            return f"_b_record_with({self.expr(ch[0])}, [{pairs}])"')
        edit(b'({args[0]}).slice().sort(_b_cmp)', b'_b_sorted({args[0]})')
        # The value-only path is used by comparisons and conversions.
        edit(b'({args[0]}).reduce((_a, _b) => _a + _b, 0)', b'_b_selected_total({args[0]})[0]')
        # A summary snapshots its source. Use the same position in the
        # original list for the binder's numeric descriptor, even after a
        # filter skipped rows or an equal-valued Float followed an Int.
        edit(b"""        lines = [f"const {src} = ({self.expr(e.operands[0])}).slice();"]
        loop_lines = []
        result_entries = []
""", b"""        source = e.operands[0]
        original, index = self._fresh("source"), self._fresh("index")
        lines = [f"const {original} = {self.expr(source)}; const {src} = {original}.slice();"]
        loop = f"for (const {binder} of {src})"
        element = self._base_type(source.typ.args[0])
        tag = None
        if element.name in ("Float", "Any"):
            tag = f"_b_field_shape({original}, {index}, {json.dumps(_descriptor(element))})"
            loop = f"for (const [{index}, {binder}] of {src}.entries())"
        with self._value_scope({e.data["binder"]: tag}):
            return self._summary_fields(e, src, lines, loop)

    def _summary_fields(self, e, src, lines, loop):
        loop_lines = []
        result_entries = []
        selected = []
""")
        # A summary can later be converted to Dict[Text,Any], losing
        # static field types. Keep Float sums and constant extrema too.
        marker = b'            if reducer == "count" and guard_idx is None:'
        edit(marker, b"""            if (val_idx is not None and e.operands[val_idx].typ == FLOAT and
                    (reducer == "sum" or not self._selected_result(e.operands[val_idx]))):
                selected.append(f"[{json.dumps(label)}, ['Float']]")
""" + marker)
        extrema = b'            elif reducer in ("min", "max"):\n'
        edit(extrema, b"""            elif (reducer in ("min", "max") and e.operands[val_idx].typ == FLOAT and
                  self._selected_result(e.operands[val_idx])):
                lines.append(f"let {acc} = null;")
                cand = self._fresh("candidate")
                cmp_op = "<" if reducer == "min" else ">"
                term = self._selected_pair(e.operands[val_idx])
                upd = (f"const {cand} = {term}; "
                       f"if ({acc} === null || {cand}[0] {cmp_op} {acc}[0]) {acc} = {cand};")
                result_entries.append(f"{json.dumps(label)}: ({acc} === null ? {json.dumps(default)} : {acc}[0])")
                selected.append(f"[{json.dumps(label)}, {acc} === null ? ['Float'] : {acc}[1]]")
""" + extrema)
        edit(b'lines.append(f"for (const {binder} of {src}) {{ " + " ".join(loop_lines) + " }")',
             b'lines.append(f"{loop} {{ " + " ".join(loop_lines) + " }")')
        edit(b'        lines.append("return {" + ", ".join(result_entries) + "};")',
             b"""        record = "{" + ", ".join(result_entries) + "}"
        if selected:
            record = "_b_shaped(" + record + ", ['Record', " + ", ".join(selected) + "])"
        lines.append("return " + record + ";")""")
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

    @staticmethod
    def _base_type(typ):
        while typ.name == "Option":
            typ = typ.args[0]
        return typ

    def _selected_result(self, value):
        if self._base_type(value.typ).name in ("Any", "Float") and (
                self._name_tag(value) is not None or
                value.op in ("let_expr", "bind", "match", "lookup", "index", "field", "record_field", "coalesce", "conditional")):
            return True
        if (value.op == "core" and value.data in ("min_of", "max_of") and
                self._base_type(value.typ) == FLOAT):
            return True
        if self._base_type(value.typ).name == "Any":
            return (value.op in ("builtin_from_json_preview", "guard") or
                    (value.op == "call" and self._dynamic_call(value)))
        return value.typ == FLOAT and (
            value.op in ("add", "sub", "mul", "mod", "neg") or
            (value.op == "core" and value.data in ("round", "sum", "min", "max", "abs")) or
            (value.op == "builtin" and value.data in ("clamp", "abs", "scalar")))

    def _selected_let(self, e, paired):
        # Evaluate the initializer in the enclosing scope. Both the local
        # and its descriptor must stop being visible at the end of the body.
        value, result = e.operands
        name = _js_name(e.data)
        if self._selected_result(value) or self._base_type(value.typ) == FLOAT:
            tag = self._fresh("selected")
            arg = self._selected_pair(value)
            name = f"[{name}, {tag}]"
        else:
            tag = None
            arg = self.expr(value)
        with self._value_scope({e.data: tag}):
            body = self._selected_pair(result) if paired else self.expr(result)
        return f"((({name}) => ({body}))({arg}))"

    def _selected_pair(self, value):
        # Keep each operand and descriptor together all the way through
        # nested selections. Evaluate each expression once in source order.
        if value.op == "name" or not self._selected_result(value):
            return f"[{self.expr(value)}, {self._number_type(value)}]"
        if value.op in ("let_expr", "bind"):
            return self._selected_let(value, True)
        if value.op == "match":
            return self._match(value, paired=True)
        if value.op == "call":
            return self._call_with_kinds(value, paired=True)
        if value.op == "builtin" and value.data == "scalar":
            # Removing a unit is an identity on the underlying number.
            # A conversion may have widened it, or a clamp selected an Int.
            return self._selected_pair(value.operands[0])
        if value.op == "builtin_from_json_preview":
            return f"_b_json_pair({self.expr(value.operands[0])})"
        if value.op == "guard":
            # Any is the identity guard. Keep the operand's runtime kind.
            return self._selected_pair(value.operands[0])
        if value.op in ("index", "lookup", "field", "record_field"):
            owner = self.expr(value.operands[0])
            key = json.dumps(value.data) if value.op in ("field", "record_field") else self.expr(value.operands[1])
            desc = json.dumps(_descriptor(self._base_type(value.typ)))
            return f"_b_selected_lookup({owner}, {key}, {desc})"
        if value.op == "conditional":
            cond, yes, no = value.operands
            return f"(({self.expr(cond)}) ? {self._selected_pair(yes)} : {self._selected_pair(no)})"
        if value.op == "coalesce":
            earlier, later = value.operands
            first = self._selected_pair(earlier)
            tag = self._fresh("optional")
            return f"(({tag}) => {tag}[0] == null ? {self._selected_pair(later)} : {tag})({first})"
        if value.op == "neg" or (value.op in ("core", "builtin") and value.data == "abs"):
            result = "-p[0]" if value.op == "neg" else "_b_b_abs(p[0])"
            return f"((p) => [{result}, p[1]])({self._selected_pair(value.operands[0])})"
        if value.op == "core" and value.data in ("min_of", "max_of"):
            return f"_b_selected_extreme({self.expr(value.operands[0])}, {json.dumps(value.data == 'max_of')})"
        if value.op == "core" and value.data == "sum":
            return f"_b_selected_total({self.expr(value.operands[0])})"
        args = ", ".join(self._selected_pair(c) for c in value.operands)
        if value.op in ("add", "sub", "mul", "mod", "core"):
            op = value.data if value.op == "core" else value.op
            return f"_b_selected_number({json.dumps(op)}, {args})"
        return f"((x,l,h) => x[0] < l[0] ? l : x[0] > h[0] ? h : x)({args})"

    def _comprehension(self, e):
        # Evaluate a source once. The predicate and value for each retained
        # element run before advancing, including when either consumes input.
        source, *rest = e.operands
        is_dict = e.op == "each" and e.data["shape"] == "dict"
        names = [e.data] if e.op == "list_comp" else e.data["binders"]
        key = rest.pop(0) if is_dict else None
        value = rest.pop(0)
        src, out = self._fresh("source"), self._fresh("out")
        source_js = self.expr(source)
        kind = source.typ.name
        pairs = len(names) == 2
        if kind == "Any":
            iterable = f"_b_iter({src}, {json.dumps(pairs)})"
            element = source.typ
        elif kind == "Dict":
            iterable = f"_b_entries({src})" if pairs else f"_b_keys({src})"
            element = source.typ.args[1 if pairs else 0]
        else:
            iterable = src
            element = source.typ.args[0]
        binder = _js_name(names[-1])
        element = self._base_type(element)
        index = _js_name(names[0]) if pairs else None
        tag = None
        if element.name in ("Float", "Any"):
            if not pairs:
                index = self._fresh("index")
                iterable += ".entries()"
            tag = f"_b_field_shape({src}, {index}, {json.dumps(_descriptor(element))})"
        if index is not None:
            binder = f"[{index}, {binder}]"

        with self._value_scope({**dict.fromkeys(names), names[-1]: tag}):
            test = f"if (!({self.expr(rest[0])})) continue; " if rest else ""
            selected = self._selected_result(value) or self._base_type(value.typ) == FLOAT
            key_js = self.expr(key) if is_dict else f"{out}.length"
            item = self._selected_pair(value) if selected else self.expr(value)
        if is_dict or selected:
            item = f"[{key_js}, {item}]"
        if selected:
            result = f"_b_selected_collection({out}, {json.dumps(not is_dict)})"
        else:
            result = f"_b_dict({out})" if is_dict else out
        return (f"(() => {{ const {src} = {source_js}; const {out} = []; "
                f"for (const {binder} of {iterable}) {{ {test}{out}.push({item}); }} "
                f"return {result}; }})()")

    def expr(self, e: ExprIR) -> str:
        if e.op in ("list_comp", "each"):
            return self._comprehension(e)
        if e.op in ("let_expr", "bind"):
            return self._selected_let(e, False)
        if e.op == "match":
            return self._match(e, paired=False)
        if e.op in ("list", "dict", "record", "record_make", "enum_make"):
            return self._aggregate(e)
        if e.op == "call" and self._dynamic_call(e):
            return self._call_with_kinds(e, paired=False)
        if (e.op == "guard" and self._base_type(e.typ) == INT and
                self._base_type(e.operands[0].typ).name == "Any"):
            return f"_b_guard_pair({self._selected_pair(e.operands[0])}, {json.dumps(_descriptor(e.typ))})"
        # A dynamically decoded Number needs the same display information
        # for print, both text conversions and both JSON encoders.
        if (e.op == "builtin" and e.data == "json_encode" and
                e.operands[0].typ.name in ("Float", "List", "Dict", "Record", "Option", "Any")):
            mode = "'compact'"
        elif (e.op == "core" and e.data == "to_json" and
              self._base_type(e.operands[0].typ).name in ("Float", "Any")):
            mode = "true"
        elif ((e.op == "builtin" and e.data == "to_text") or
              (e.op == "core" and e.data == "text")):
            return f"_b_selected_text({self._selected_pair(e.operands[0])}, {json.dumps(e.op == 'core')})"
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


from ._preview_js_values import ValueFlow


class JavaScriptLowerer(ValueFlow):""")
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
        self._dynamic = self._dynamic_functions(program)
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
