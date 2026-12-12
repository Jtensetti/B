"""Numeric descriptors at Preview JavaScript data and lexical boundaries.

Number does not distinguish an Int from an integral Float. The checked
lowerers carry a descriptor beside a scalar, or on its owning aggregate in
a WeakMap. Keep all generated data and foreign arguments as plain values.
"""
from contextlib import contextmanager
import json


class ValueFlow:
    _needs_kinds = True

    @contextmanager
    def _value_scope(self, bindings):
        """Install lexical descriptors only while lowering this scope."""
        before = getattr(self, "_locals", set()), getattr(self, "_local_tags", {})
        self._locals = before[0] | bindings.keys()
        self._local_tags = {**before[1], **bindings}
        try:
            yield
        finally:
            self._locals, self._local_tags = before

    def _aggregate(self, e):
        """Keep values in the evaluation order already chosen by the checker."""
        values = e.operands
        if e.op == "dict":
            keys = map(self.expr, values[::2])
            values = values[1::2]
        elif e.op in ("record", "record_make"):
            keys = map(json.dumps, e.data if e.op == "record" else e.data["fields"])
        else:
            keys = range(len(values))
        indexed = e.op in ("list", "enum_make")
        # A plain list or dictionary of non-numeric elements needs no map.
        # The payload of a variant has a separate type for each position.
        if e.op in ("list", "dict") and not any(
                self._selected_result(v) or self._base_type(v.typ).name == "Float" for v in values):
            if indexed:
                return "[" + ", ".join(map(self.expr, values)) + "]"
            items = ", ".join(f"[{k}, {self.expr(v)}]" for k, v in zip(keys, values))
            return f"_b_dict([{items}])"
        items = ", ".join(f"[{k}, {self._selected_pair(v)}]" for k, v in zip(keys, values))
        result = f"_b_selected_collection([{items}], {json.dumps(indexed)})"
        if e.op == "enum_make":
            return f"({{__tag: {json.dumps(e.data['variant'])}, __args: {result}}})"
        return result

    def _match(self, e, *, paired):
        from .lowering_js import _js_name

        scrutinee = self._fresh("scrut")
        parts = [f"const {scrutinee} = {self.expr(e.operands[0])};"]
        for arm, (variant, names) in zip(e.operands[1:], e.data["arms"]):
            condition = "" if variant is None else f"if ({scrutinee}.__tag === {json.dumps(variant)}) "
            parts.append(condition + "{")
            bindings = {}
            for index, name in enumerate(names):
                if name == "_":
                    continue
                args = f"{scrutinee}.__args"
                parts.append(f"const {_js_name(name)} = {args}[{index}];")
                declared = f"_b_enum_types.get({json.dumps(e.data['enum'])}).get({json.dumps(variant)})[{index}]"
                bindings[name] = f"_b_field_shape({args}, {index}, {declared})"
            with self._value_scope(bindings):
                result = self._selected_pair(arm) if paired else self.expr(arm)
            parts.append(f"return ({result}); }}")
        return "(() => { " + " ".join(parts) + " throw new Error('Non-exhaustive match'); })()"

    def _dynamic_functions(self, program):
        # Only internal Bee calls with a scalar Any boundary need a second
        # channel. In particular a JS import must not see an extra argument.
        return {s.name for s in program.statements if self._needs_kinds and s.op in ("fn", "view") and (
            self._base_type(s.typ).name == "Any" or
            any(self._base_type(t).name == "Any" for _, t in s.params))}

    def _dynamic_call(self, value):
        target = value.operands[0]
        return target.op == "name" and target.data in self._dynamic

    def _call_with_kinds(self, value, *, paired):
        fn, *args = value.operands
        pairs = ", ".join(map(self._selected_pair, args))
        call = f"_b_apply({self.expr(fn)}, [{pairs}])"
        if not paired and self._base_type(value.typ).name == "Any":
            return call + "[0]"
        return call

    def _parameters(self, declaration):
        from .lowering_js import _js_name

        params = [_js_name(n) for n, _ in declaration.params]
        dynamic = declaration.name in self._dynamic
        if dynamic:
            params.append("_b_arg_kinds = null")
        bindings = {}
        for i, (name, typ) in enumerate(declaration.params):
            bindings[name] = (f"(_b_arg_kinds?.[{i}] ?? ['Any'])"
                              if dynamic and self._base_type(typ).name == "Any" else None)
        return ", ".join(params), bindings

    def _function(self, s):
        from .lowering_js import _js_guard, _js_name

        params, bindings = self._parameters(s)
        lines = [f"function {_js_name(s.name)}({params}) {{"]
        for name, typ in s.params:
            param = _js_name(name)
            lines.append(f"  {param} = {_js_guard(param, typ)};")
        with self._value_scope(bindings):
            if s.requires is not None:
                message = json.dumps(f"Precondition of {s.name} failed")
                lines.append(f"  _b_assert({self.expr(s.requires)}, {message});")
            paired = s.name in self._dynamic and self._base_type(s.typ).name == "Any"
            if paired:
                lines.append(f"  const [_b_result, _b_result_kind] = {self._selected_pair(s.expr)};")
            else:
                lines.append(f"  const _b_result = {_js_guard(self.expr(s.expr), s.typ)};")
            if s.ensures is not None:
                message = json.dumps(f"Postcondition of {s.name} failed")
                with self._value_scope({"result": "_b_result_kind" if paired else None}):
                    lines.append("  { const result = _b_result;")
                    lines.append(f"    _b_assert({self.expr(s.ensures)}, {message}); }}")
        if paired:
            lines.append("  if (_b_arg_kinds) return [_b_result, _b_result_kind];")
        lines.extend(["  return _b_result;", "}"])
        return "\n".join(lines)

    def _web_handlers(self, program):
        """Evaluate all right-hand sides before changing any state or kind."""
        from .lowering_js import _js_name

        for action in program.actions:
            params, bindings = self._parameters(action)
            yield f"function _act_{_js_name(action.name)}({params}) {{"
            updates = []
            with self._value_scope(bindings):
                for name, rhs in action.updates:
                    target = f"_state.{_js_name(name)}"
                    temporary = self._fresh("next")
                    if name in self._state_kinds:
                        target = f"[{target}, {self._state_kinds[name]}]"
                        value = self._selected_pair(rhs)
                    else:
                        value = self.expr(rhs)
                    yield f"  const {temporary} = {value};"
                    updates.append(f"  {target} = {temporary};")
            yield from updates
            yield "  _recompute();"
            yield "  _render();"
            yield "}"
        for view in program.views:
            params, bindings = self._parameters(view)
            with self._value_scope(bindings):
                yield f"function {_js_name(view.name)}({params}) {{ return {self.expr(view.body)}; }}"
