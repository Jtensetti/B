"""Static checking helpers for B 0.21 styles, colors, WCAG contrast, layout units, and UI/SVG nodes."""
from __future__ import annotations

from typing import Any

from .ir import ExprIR, StyleDef
from .types import (
    ACTION, BOOL, COLOR, FLOAT, INT, STYLE, SVG_NODE, TEXT, VIEW, BError, Type,
    action_type, assignable, dim_of, is_dim_numeric, is_numeric, is_struct_record, struct_fields,
)
from .web_types import (
    DURATION_UNITS, LENGTH_UNITS, STYLE_PROPS, SVG_BUILTINS, UI_BUILTINS, UI_CONTAINERS,
    UNIT_TO_CSS, check_wcag_contrast, contrast_ratio, is_large_text_style, parse_hex_color, validate_rgb,
)


def check_style_decl(compiler: Any, name: str, parent: str | None, raw_props: tuple[tuple[str, Any], ...]) -> tuple[StyleDef, dict[str, Any]]:
    """Validate a `style` declaration: property names, CSS units, non-negative bounds, and WCAG AA contrast."""
    if name in compiler.styles or name in compiler.symbols:
        raise BError("E_NAME", f"Redefinition of style {name}")
    merged_props: dict[str, Any] = {}
    merged_meta: dict[str, Any] = {}
    if parent is not None:
        if parent not in compiler.styles:
            raise BError("E_NAME", f"Unknown parent style {parent}")
        for k, v in compiler.styles[parent].props:
            merged_props[k] = v
        merged_meta.update(compiler.style_meta.get(parent, {}))

    seen: set[str] = set()
    for prop, raw_expr in raw_props:
        if prop in seen:
            raise BError("E_NAME", f"Duplicate property {prop} in style {name}")
        seen.add(prop)
        if prop not in STYLE_PROPS:
            raise BError("E_STYLE_PROP", f"Unknown style property {prop!r} in style {name}")
        kind, extra = STYLE_PROPS[prop]
        val = compiler.infer(raw_expr)
        const = val.constant
        if kind == "color":
            if val.type != COLOR:
                raise BError("E_TYPE", f"Style {name}.{prop}: expected Color (use hex(...) or rgb(...)), got {val.type}")
            if not isinstance(const, tuple) or len(const) != 4:
                raise BError("E_COLOR", f"Style {name}.{prop} requires a statically known Color")
            merged_props[prop] = const[3]
            merged_meta[prop] = const
        elif kind in ("length_nonneg", "length_pos", "length_any"):
            dim = dim_of(val.type)
            if dim not in LENGTH_UNITS:
                raise BError(
                    "E_UNIT",
                    f"Style {name}.{prop} requires a layout length unit ({', '.join(sorted(LENGTH_UNITS))}), got {val.type}",
                )
            if not isinstance(const, (int, float)) or type(const) is bool:
                raise BError("E_LAYOUT", f"Style {name}.{prop} requires a constant length value")
            if kind == "length_nonneg" and const < 0:
                raise BError("E_LAYOUT", f"Style {name}.{prop} cannot be negative ({const}{UNIT_TO_CSS[dim]})")
            if kind == "length_pos" and const <= 0:
                raise BError("E_LAYOUT", f"Style {name}.{prop} must be positive ({const}{UNIT_TO_CSS[dim]})")
            css_val = f"{const}{UNIT_TO_CSS[dim]}"
            merged_props[prop] = css_val
            merged_meta[prop] = (const, dim)
        elif kind == "pos_int":
            if val.type != INT:
                raise BError("E_TYPE", f"Style {name}.{prop}: expected Int, got {val.type}")
            if type(const) is not int or const <= 0:
                raise BError("E_LAYOUT", f"Style {name}.{prop} must be a positive Int (got {const!r})")
            merged_props[prop] = const
            merged_meta[prop] = const
        elif kind == "duration_nonneg":
            dim = dim_of(val.type)
            if dim not in DURATION_UNITS:
                raise BError("E_UNIT", f"Style {name}.{prop} requires duration unit ms, got {val.type}")
            if not isinstance(const, (int, float)) or type(const) is bool or const < 0:
                raise BError("E_LAYOUT", f"Style {name}.{prop} must be a non-negative ms duration")
            merged_props[prop] = f"{const}ms"
            merged_meta[prop] = (const, dim)
        elif kind == "opacity":
            if val.type not in (INT, FLOAT):
                raise BError("E_TYPE", f"Style {name}.{prop}: expected Float in 0.0..1.0, got {val.type}")
            if not isinstance(const, (int, float)) or type(const) is bool or not (0.0 <= float(const) <= 1.0):
                raise BError("E_LAYOUT", f"Style {name}.{prop} must be between 0.0 and 1.0 (got {const!r})")
            merged_props[prop] = float(const)
            merged_meta[prop] = float(const)
        elif kind == "enum":
            if val.type != TEXT or type(const) is not str:
                raise BError("E_TYPE", f"Style {name}.{prop}: expected Text literal, got {val.type}")
            if const not in extra:
                raise BError("E_STYLE_VALUE", f"Style {name}.{prop}: invalid value {const!r}; allowed: {', '.join(sorted(extra))}")
            merged_props[prop] = extra[const]
            merged_meta[prop] = const

    if "color" in merged_meta and "bg" in merged_meta:
        check_wcag_contrast(
            merged_meta["color"], merged_meta["bg"],
            f"Style {name}",
            large_text=is_large_text_style(merged_meta),
        )
    sdef = StyleDef(name, parent, tuple(merged_props.items()))
    return sdef, merged_meta


def _split_ui_args(name: str, raw_args: tuple[Any, ...]) -> tuple[list[Any], dict[str, Any]]:
    pos: list[Any] = []
    named: dict[str, Any] = {}
    for arg in raw_args:
        if isinstance(arg, tuple) and len(arg) == 3 and arg[0] == "named":
            _, k, expr = arg
            if k in named:
                raise BError("E_NAME", f"Duplicate argument {k!r} to {name}")
            named[k] = expr
        else:
            pos.append(arg)
    return pos, named


def _require_nonempty_text(val: Any, context: str) -> None:
    if val.type != TEXT:
        raise BError("E_TYPE", f"{context}: expected Text, got {val.type}")
    if type(val.constant) is str and not val.constant.strip():
        raise BError("E_A11Y", f"{context}: accessible text/label cannot be empty")


def _check_px_dim(val: Any, context: str, *, allow_zero: bool = False) -> None:
    dim = dim_of(val.type)
    if dim != "px":
        raise BError("E_UNIT", f"{context}: expected px unit (e.g. 320 as px), got {val.type}")
    if isinstance(val.constant, (int, float)) and type(val.constant) is not bool:
        if (val.constant < 0) if allow_zero else (val.constant <= 0):
            op_txt = "non-negative" if allow_zero else "positive"
            raise BError("E_LAYOUT", f"{context}: must be {op_txt}, got {val.constant}px")


def _check_optional_style(compiler: Any, named: dict[str, Any], symbols: dict[str, Any], context: str) -> tuple[ExprIR | None, dict[str, Any] | None]:
    if "style" not in named:
        return None, None
    sv = compiler.infer(named["style"], symbols)
    compiler._check_type(sv, STYLE, f"{context} style")
    meta = sv.constant if isinstance(sv.constant, dict) else None
    return sv.node, meta


def _check_optional_text_prop(compiler: Any, named: dict[str, Any], key: str, symbols: dict[str, Any], context: str) -> ExprIR | None:
    if key not in named:
        return None
    v = compiler.infer(named[key], symbols)
    compiler._check_type(v, TEXT, f"{context} {key}")
    return v.node


def _extract_children(compiler: Any, name: str, pos: list[Any], named: dict[str, Any], symbols: dict[str, Any],
                      elem_type: Type = VIEW) -> ExprIR:
    raw = named.get("children")
    if raw is None and pos:
        raw = pos[-1]
        pos.pop()
    if raw is None:
        return ExprIR("list", Type("List", (elem_type,)))
    cv = compiler.infer(raw, symbols, expected_type=Type("List", (elem_type,)))
    compiler._check_type(cv, Type("List", (elem_type,)), f"{name} children")
    return cv.node


def check_ui_call(compiler: Any, name: str, raw_args: tuple[Any, ...], symbols: dict[str, Any]) -> Any | None:
    """Type-check built-in UI and SVG constructors, enforcing A11Y, event, layout, and unit rules."""
    if name not in UI_BUILTINS and name not in SVG_BUILTINS:
        return None

    pos, named = _split_ui_args(name, raw_args)

    def _reject_unknown(allowed: set[str]) -> None:
        bad = set(named) - allowed
        if bad:
            raise BError("E_NAME", f"Unknown argument(s) {', '.join(sorted(bad))} to {name}")

    def _emit_ui(tag: str, props: list[tuple[str, ExprIR]], children: ExprIR | None = None,
                 extra: dict[str, Any] | None = None, result_type: Type = VIEW) -> Any:
        operands = [node for _, node in props]
        prop_names = [k for k, _ in props]
        has_children = children is not None
        if children is not None:
            operands.append(children)
        data: dict[str, Any] = {"tag": tag, "props": tuple(prop_names), "has_children": has_children}
        if extra:
            data.update(extra)
        return compiler.val(result_type, "ui_node" if result_type == VIEW else "svg_node", *operands, data=data)

    if name == "empty":
        _reject_unknown(set())
        if pos:
            raise BError("E_ARITY", f"empty() takes 0 arguments, got {len(pos)}")
        return _emit_ui("empty", [])

    if name == "divider":
        _reject_unknown({"style"})
        if pos:
            raise BError("E_ARITY", f"divider() takes no positional arguments, got {len(pos)}")
        props: list[tuple[str, ExprIR]] = []
        snode, _ = _check_optional_style(compiler, named, symbols, "divider")
        if snode is not None:
            props.append(("style", snode))
        return _emit_ui("divider", props)

    if name == "group":
        _reject_unknown({"children"})
        children = _extract_children(compiler, name, pos, named, symbols, VIEW)
        if pos:
            raise BError("E_ARITY", f"group expects 1 List[View] argument, got extra positional args")
        return _emit_ui("group", [], children)

    if name == "page":
        _reject_unknown({"title", "style", "children", "id"})
        children = _extract_children(compiler, name, pos, named, symbols, VIEW)
        raw_title = named.get("title") or (pos.pop(0) if pos else None)
        if raw_title is None:
            raise BError("E_A11Y", "page requires a non-empty title")
        if pos:
            raise BError("E_ARITY", "Unexpected extra positional arguments to page")
        tv = compiler.infer(raw_title, symbols)
        _require_nonempty_text(tv, "page title")
        props = [("title", tv.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, "page")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "page")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("page", props, children)

    if name in UI_CONTAINERS:
        _reject_unknown({"style", "children", "id", "label", "on_click"})
        children = _extract_children(compiler, name, pos, named, symbols, VIEW)
        if pos:
            raise BError("E_ARITY", f"Unexpected extra positional arguments to {name}")
        props = []
        snode, _ = _check_optional_style(compiler, named, symbols, name)
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, name)
        if idn is not None:
            props.append(("id", idn))
        if "label" in named:
            lv = compiler.infer(named["label"], symbols)
            _require_nonempty_text(lv, f"{name} label")
            props.append(("label", lv.node))
        if "on_click" in named:
            if "label" not in named:
                raise BError("E_A11Y", f"Clickable {name} requires an accessible label (or use button)")
            ev = compiler.infer(named["on_click"], symbols)
            if ev.type != ACTION:
                raise BError("E_EVENT", f"{name} on_click expects 0-arg Action, got {ev.type}")
            props.append(("on_click", ev.node))
        return _emit_ui(name, props, children)

    if name == "heading":
        _reject_unknown({"level", "text", "style", "id"})
        raw_level = named.get("level") if "level" in named else (pos.pop(0) if pos else None)
        raw_text = named.get("text") if "text" in named else (pos.pop(0) if pos else None)
        if raw_level is None or raw_text is None or pos:
            raise BError("E_ARITY", "heading expects (level: Int, text: Text, style?: Style)")
        lv = compiler.infer(raw_level, symbols)
        compiler._check_type(lv, INT, "heading level")
        if type(lv.constant) is int and not (1 <= lv.constant <= 6):
            raise BError("E_A11Y", f"heading level must be between 1 and 6, got {lv.constant}")
        tv = compiler.infer(raw_text, symbols)
        _require_nonempty_text(tv, "heading text")
        props = [("level", lv.node), ("text", tv.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, "heading")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "heading")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("heading", props, extra={"large_text": True})

    if name in ("text", "badge"):
        _reject_unknown({"text", "style", "id"})
        raw_text = named.get("text") if "text" in named else (pos.pop(0) if pos else None)
        if raw_text is None or pos:
            raise BError("E_ARITY", f"{name} expects (content: Text, style?: Style)")
        tv = compiler.infer(raw_text, symbols)
        compiler._check_type(tv, TEXT, f"{name} content")
        props = [("text", tv.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, name)
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, name)
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui(name, props)

    if name == "metric":
        _reject_unknown({"label", "value", "style", "id"})
        raw_label = named.get("label") if "label" in named else (pos.pop(0) if pos else None)
        raw_val = named.get("value") if "value" in named else (pos.pop(0) if pos else None)
        if raw_label is None or raw_val is None or pos:
            raise BError("E_ARITY", "metric expects (label: Text, value: Text, style?: Style)")
        lv = compiler.infer(raw_label, symbols)
        _require_nonempty_text(lv, "metric label")
        vv = compiler.infer(raw_val, symbols)
        compiler._check_type(vv, TEXT, "metric value")
        props = [("label", lv.node), ("value", vv.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, "metric")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "metric")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("metric", props)

    if name == "button":
        _reject_unknown({"text", "label", "on_click", "style", "id", "disabled"})
        raw_text = named.get("text") or named.get("label") or (pos.pop(0) if pos else None)
        raw_click = named.get("on_click") or (pos.pop(0) if pos else None)
        if raw_text is None or raw_click is None or pos:
            raise BError("E_ARITY", "button expects (label: Text, on_click: Action, style?: Style)")
        tv = compiler.infer(raw_text, symbols)
        _require_nonempty_text(tv, "button label")
        ev = compiler.infer(raw_click, symbols)
        if ev.type != ACTION:
            raise BError("E_EVENT", f"button on_click expects 0-arg Action, got {ev.type}")
        props = [("text", tv.node), ("on_click", ev.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, "button")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "button")
        if idn is not None:
            props.append(("id", idn))
        if "disabled" in named:
            dv = compiler.infer(named["disabled"], symbols)
            compiler._check_type(dv, BOOL, "button disabled")
            props.append(("disabled", dv.node))
        return _emit_ui("button", props)

    if name == "input":
        _reject_unknown({"value", "label", "on_input", "placeholder", "style", "id"})
        raw_label = named.get("label") if "label" in named else (pos.pop(0) if pos else None)
        if pos or "value" not in named or raw_label is None or "on_input" not in named:
            raise BError("E_A11Y" if raw_label is None else "E_ARITY",
                         "input requires value, label, and on_input")
        vv = compiler.infer(named["value"], symbols)
        compiler._check_type(vv, TEXT, "input value")
        lv = compiler.infer(raw_label, symbols)
        _require_nonempty_text(lv, "input label")
        ev = compiler.infer(named["on_input"], symbols)
        if ev.type != action_type((TEXT,)):
            raise BError("E_EVENT", f"input on_input expects Action[Text], got {ev.type}")
        props = [("value", vv.node), ("label", lv.node), ("on_input", ev.node)]
        ph = _check_optional_text_prop(compiler, named, "placeholder", symbols, "input")
        if ph is not None:
            props.append(("placeholder", ph))
        snode, _ = _check_optional_style(compiler, named, symbols, "input")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "input")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("input", props)

    if name == "number_input":
        _reject_unknown({"value", "label", "on_input", "min", "max", "step", "style", "id"})
        raw_label = named.get("label") if "label" in named else (pos.pop(0) if pos else None)
        if pos or "value" not in named or raw_label is None or "on_input" not in named:
            raise BError("E_A11Y" if raw_label is None else "E_ARITY",
                         "number_input requires value, label, and on_input")
        vv = compiler.infer(named["value"], symbols)
        if not is_numeric(vv.type):
            raise BError("E_TYPE", f"number_input value must be numeric, got {vv.type}")
        lv = compiler.infer(raw_label, symbols)
        _require_nonempty_text(lv, "number_input label")
        ev = compiler.infer(named["on_input"], symbols)
        if ev.type.name != "Action" or len(ev.type.args) != 1 or not assignable(vv.type, ev.type.args[0]):
            raise BError("E_EVENT", f"number_input on_input expects Action[{vv.type}], got {ev.type}")
        props = [("value", vv.node), ("label", lv.node), ("on_input", ev.node)]
        is_int_input = (ev.type.args[0] == INT or (ev.type.args[0].name == "Int" and len(ev.type.args[0].args) == 1))
        for opt_k in ("min", "max", "step"):
            if opt_k in named:
                ov = compiler.infer(named[opt_k], symbols)
                if not is_numeric(ov.type):
                    raise BError("E_TYPE", f"number_input {opt_k} must be numeric, got {ov.type}")
                props.append((opt_k, ov.node))
        snode, _ = _check_optional_style(compiler, named, symbols, "number_input")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "number_input")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("number_input", props, extra={"is_int": is_int_input})

    if name == "select":
        _reject_unknown({"value", "label", "options", "on_change", "style", "id"})
        raw_label = named.get("label") if "label" in named else (pos.pop(0) if pos else None)
        if pos or "value" not in named or raw_label is None or "options" not in named or "on_change" not in named:
            raise BError("E_A11Y" if raw_label is None else "E_ARITY",
                         "select requires value, label, options, and on_change")
        vv = compiler.infer(named["value"], symbols)
        compiler._check_type(vv, TEXT, "select value")
        lv = compiler.infer(raw_label, symbols)
        _require_nonempty_text(lv, "select label")
        ov = compiler.infer(named["options"], symbols)
        compiler._check_type(ov, Type("List", (TEXT,)), "select options")
        ev = compiler.infer(named["on_change"], symbols)
        if ev.type != action_type((TEXT,)):
            raise BError("E_EVENT", f"select on_change expects Action[Text], got {ev.type}")
        props = [("value", vv.node), ("label", lv.node), ("options", ov.node), ("on_change", ev.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, "select")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "select")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("select", props)

    if name == "toggle":
        _reject_unknown({"checked", "label", "on_toggle", "style", "id"})
        raw_label = named.get("label") if "label" in named else (pos.pop(0) if pos else None)
        if pos or "checked" not in named or raw_label is None or "on_toggle" not in named:
            raise BError("E_A11Y" if raw_label is None else "E_ARITY",
                         "toggle requires checked, label, and on_toggle")
        cv = compiler.infer(named["checked"], symbols)
        compiler._check_type(cv, BOOL, "toggle checked")
        lv = compiler.infer(raw_label, symbols)
        _require_nonempty_text(lv, "toggle label")
        ev = compiler.infer(named["on_toggle"], symbols)
        if ev.type not in (ACTION, action_type((BOOL,))):
            raise BError("E_EVENT", f"toggle on_toggle expects Action or Action[Bool], got {ev.type}")
        props = [("checked", cv.node), ("label", lv.node), ("on_toggle", ev.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, "toggle")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "toggle")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("toggle", props, extra={"passes_bool": ev.type == action_type((BOOL,))})

    if name == "progress_bar":
        _reject_unknown({"value", "max", "label", "color", "style", "id"})
        raw_label = named.get("label") if "label" in named else (pos.pop(0) if pos else None)
        if pos or "value" not in named or "max" not in named or raw_label is None:
            raise BError("E_A11Y" if raw_label is None else "E_ARITY",
                         "progress_bar requires value, max, and label")
        vv = compiler.infer(named["value"], symbols)
        mv = compiler.infer(named["max"], symbols)
        if not is_numeric(vv.type) or not is_numeric(mv.type):
            raise BError("E_TYPE", f"progress_bar value and max must be numeric, got {vv.type}, {mv.type}")
        if dim_of(vv.type) != dim_of(mv.type):
            raise BError(compiler._mismatch_code(vv.type, mv.type),
                         f"progress_bar value ({vv.type}) and max ({mv.type}) have incompatible units")
        if isinstance(mv.constant, (int, float)) and type(mv.constant) is not bool and mv.constant <= 0:
            raise BError("E_LAYOUT", f"progress_bar max must be positive, got {mv.constant}")
        lv = compiler.infer(raw_label, symbols)
        _require_nonempty_text(lv, "progress_bar label")
        props = [("value", vv.node), ("max", mv.node), ("label", lv.node)]
        if "color" in named:
            cv = compiler.infer(named["color"], symbols)
            compiler._check_type(cv, COLOR, "progress_bar color")
            props.append(("color", cv.node))
        snode, _ = _check_optional_style(compiler, named, symbols, "progress_bar")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "progress_bar")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("progress_bar", props)

    if name == "bar_chart":
        _reject_unknown({"items", "label", "width", "height", "color", "style", "id"})
        raw_label = named.get("label") if "label" in named else (pos.pop(0) if pos else None)
        if pos or "items" not in named or raw_label is None:
            raise BError("E_A11Y" if raw_label is None else "E_ARITY",
                         "bar_chart requires items and label")
        iv = compiler.infer(named["items"], symbols)
        if iv.type.name != "List":
            raise BError("E_TYPE", f"bar_chart items must be a List of records, got {iv.type}")
        elt = iv.type.args[0]
        fmap: dict[str, Type] | None = None
        if elt.name in compiler.records:
            fmap = dict(compiler.records[elt.name].fields)
        elif is_struct_record(elt):
            fmap = dict(struct_fields(elt))
        if fmap is None or "label" not in fmap or "value" not in fmap:
            raise BError("E_TYPE", f"bar_chart items must have fields label: Text and numeric value, got {elt}")
        if fmap["label"] != TEXT or not is_numeric(fmap["value"]):
            raise BError("E_TYPE", f"bar_chart items need label: Text and numeric value, got {fmap['label']}, {fmap['value']}")
        lv = compiler.infer(raw_label, symbols)
        _require_nonempty_text(lv, "bar_chart label")
        props = [("items", iv.node), ("label", lv.node)]
        if "width" in named:
            wv = compiler.infer(named["width"], symbols)
            _check_px_dim(wv, "bar_chart width")
            props.append(("width", wv.node))
        if "height" in named:
            hv = compiler.infer(named["height"], symbols)
            _check_px_dim(hv, "bar_chart height")
            props.append(("height", hv.node))
        if "color" in named:
            cv = compiler.infer(named["color"], symbols)
            compiler._check_type(cv, COLOR, "bar_chart color")
            props.append(("color", cv.node))
        snode, _ = _check_optional_style(compiler, named, symbols, "bar_chart")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "bar_chart")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("bar_chart", props)

    if name == "svg":
        _reject_unknown({"width", "height", "label", "children", "style", "id"})
        children = _extract_children(compiler, name, pos, named, symbols, SVG_NODE)
        if pos or "width" not in named or "height" not in named or "label" not in named:
            raise BError("E_A11Y" if "label" not in named else "E_ARITY",
                         "svg requires width, height, label, and children")
        wv = compiler.infer(named["width"], symbols)
        hv = compiler.infer(named["height"], symbols)
        _check_px_dim(wv, "svg width")
        _check_px_dim(hv, "svg height")
        lv = compiler.infer(named["label"], symbols)
        _require_nonempty_text(lv, "svg label")
        props = [("width", wv.node), ("height", hv.node), ("label", lv.node)]
        snode, _ = _check_optional_style(compiler, named, symbols, "svg")
        if snode is not None:
            props.append(("style", snode))
        idn = _check_optional_text_prop(compiler, named, "id", symbols, "svg")
        if idn is not None:
            props.append(("id", idn))
        return _emit_ui("svg", props, children)

    if name == "svg_rect":
        _reject_unknown({"x", "y", "width", "height", "fill", "rx"})
        if pos or not {"x", "y", "width", "height", "fill"} <= set(named):
            raise BError("E_ARITY", "svg_rect requires x, y, width, height, fill")
        props = []
        for k in ("x", "y", "width", "height"):
            v = compiler.infer(named[k], symbols)
            if not is_numeric(v.type):
                raise BError("E_TYPE", f"svg_rect {k} must be numeric, got {v.type}")
            if k in ("width", "height") and isinstance(v.constant, (int, float)) and type(v.constant) is not bool and v.constant < 0:
                raise BError("E_LAYOUT", f"svg_rect {k} cannot be negative")
            props.append((k, v.node))
        fv = compiler.infer(named["fill"], symbols)
        compiler._check_type(fv, COLOR, "svg_rect fill")
        props.append(("fill", fv.node))
        if "rx" in named:
            rv = compiler.infer(named["rx"], symbols)
            if not is_numeric(rv.type):
                raise BError("E_TYPE", f"svg_rect rx must be numeric, got {rv.type}")
            props.append(("rx", rv.node))
        return _emit_ui("rect", props, result_type=SVG_NODE)

    if name == "svg_circle":
        _reject_unknown({"cx", "cy", "r", "fill"})
        if pos or not {"cx", "cy", "r", "fill"} <= set(named):
            raise BError("E_ARITY", "svg_circle requires cx, cy, r, fill")
        props = []
        for k in ("cx", "cy", "r"):
            v = compiler.infer(named[k], symbols)
            if not is_numeric(v.type):
                raise BError("E_TYPE", f"svg_circle {k} must be numeric, got {v.type}")
            if k == "r" and isinstance(v.constant, (int, float)) and type(v.constant) is not bool and v.constant < 0:
                raise BError("E_LAYOUT", "svg_circle radius r cannot be negative")
            props.append((k, v.node))
        fv = compiler.infer(named["fill"], symbols)
        compiler._check_type(fv, COLOR, "svg_circle fill")
        props.append(("fill", fv.node))
        return _emit_ui("circle", props, result_type=SVG_NODE)

    if name == "svg_line":
        _reject_unknown({"x1", "y1", "x2", "y2", "stroke", "stroke_width"})
        if pos or not {"x1", "y1", "x2", "y2", "stroke"} <= set(named):
            raise BError("E_ARITY", "svg_line requires x1, y1, x2, y2, stroke")
        props = []
        for k in ("x1", "y1", "x2", "y2"):
            v = compiler.infer(named[k], symbols)
            if not is_numeric(v.type):
                raise BError("E_TYPE", f"svg_line {k} must be numeric, got {v.type}")
            props.append((k, v.node))
        sv = compiler.infer(named["stroke"], symbols)
        compiler._check_type(sv, COLOR, "svg_line stroke")
        props.append(("stroke", sv.node))
        if "stroke_width" in named:
            sw = compiler.infer(named["stroke_width"], symbols)
            if not is_numeric(sw.type):
                raise BError("E_TYPE", f"svg_line stroke_width must be numeric, got {sw.type}")
            props.append(("stroke_width", sw.node))
        return _emit_ui("line", props, result_type=SVG_NODE)

    if name == "svg_text":
        _reject_unknown({"x", "y", "text", "fill", "size"})
        if pos or not {"x", "y", "text", "fill"} <= set(named):
            raise BError("E_ARITY", "svg_text requires x, y, text, fill")
        props = []
        for k in ("x", "y"):
            v = compiler.infer(named[k], symbols)
            if not is_numeric(v.type):
                raise BError("E_TYPE", f"svg_text {k} must be numeric, got {v.type}")
            props.append((k, v.node))
        tv = compiler.infer(named["text"], symbols)
        compiler._check_type(tv, TEXT, "svg_text text")
        props.append(("text", tv.node))
        fv = compiler.infer(named["fill"], symbols)
        compiler._check_type(fv, COLOR, "svg_text fill")
        props.append(("fill", fv.node))
        if "size" in named:
            sv = compiler.infer(named["size"], symbols)
            _check_px_dim(sv, "svg_text size")
            props.append(("size", sv.node))
        return _emit_ui("text", props, result_type=SVG_NODE)

    return None


def _cond_key(node: ExprIR) -> str | None:
    if node.op == "name" and isinstance(node.data, str):
        return f"name:{node.data}"
    if node.op == "not" and node.operands and node.operands[0].op == "name":
        return f"not:{node.operands[0].data}"
    return None


def _resolve_style_branches(
    node: ExprIR,
    assumptions: dict[str, bool],
) -> list[tuple[str, dict[str, bool]]]:
    if node.op == "name" and isinstance(node.data, str):
        return [(node.data, assumptions)]
    if node.op == "conditional":
        ck = _cond_key(node.operands[0])
        if ck is not None and ck in assumptions:
            branch = node.operands[1] if assumptions[ck] else node.operands[2]
            return _resolve_style_branches(branch, assumptions)
        out: list[tuple[str, dict[str, bool]]] = []
        t_assump = {**assumptions, ck: True} if ck is not None else assumptions
        f_assump = {**assumptions, ck: False} if ck is not None else assumptions
        out.extend(_resolve_style_branches(node.operands[1], t_assump))
        out.extend(_resolve_style_branches(node.operands[2], f_assump))
        return out
    if node.op == "match":
        out = []
        for arm in node.operands[1:]:
            out.extend(_resolve_style_branches(arm, assumptions))
        return out
    return []


def audit_view_contrast(
    node: ExprIR,
    style_meta: dict[str, dict[str, Any]],
    ambient_bg: tuple[int, int, int, str] | None = None,
    assumptions: dict[str, bool] | None = None,
) -> None:
    """Walk checked View IR to catch foreground colors that clash with an inherited background."""
    assump = assumptions or {}
    if node.op == "ui_node":
        tag = node.data["tag"]
        prop_names = node.data["props"]
        style_idx = prop_names.index("style") if "style" in prop_names else None
        cur_bg = ambient_bg
        if tag == "page" and cur_bg is None:
            cur_bg = (255, 255, 255, "#ffffff")
        if style_idx is not None:
            s_expr = node.operands[style_idx]
            branches = _resolve_style_branches(s_expr, assump)
            if branches:
                for sname, branch_assump in branches:
                    meta = style_meta.get(sname, {})
                    own_bg = meta.get("bg")
                    own_fg = meta.get("color")
                    branch_bg = own_bg if own_bg is not None else cur_bg
                    if own_bg is None and own_fg is not None and cur_bg is not None:
                        large = bool(node.data.get("large_text")) or is_large_text_style(meta)
                        check_wcag_contrast(own_fg, cur_bg, f"{tag}({sname}) on inherited background", large_text=large)
                    for idx, child in enumerate(node.operands):
                        if idx != style_idx:
                            audit_view_contrast(child, style_meta, branch_bg, branch_assump)
                return
        for child in node.operands:
            audit_view_contrast(child, style_meta, cur_bg, assump)
        return
    for child in node.operands:
        audit_view_contrast(child, style_meta, ambient_bg, assump)
