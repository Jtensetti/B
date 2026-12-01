"""Small independent B syntax tree. No Python source is evaluated as B source."""
from __future__ import annotations
from contextvars import ContextVar
from dataclasses import dataclass
from functools import cache
from typing import Any
from lark import Lark, Token, Transformer
from lark.exceptions import LarkError, UnexpectedCharacters, UnexpectedToken, VisitError
from importlib import resources
import re
import unicodedata

@dataclass(frozen=True)
class Expr:
    kind: str
    parts: tuple[Any, ...]

@dataclass(frozen=True)
class Quantity:
    """A literal with a unit in an example, such as 9.5 gal."""
    value: int | float
    unit: tuple

@dataclass(frozen=True)
class Stmt:
    kind: str
    parts: tuple[Any, ...]

class ToModel(Transformer):
    def start(self, values): return list(values)
    def names(self, xs): return [str(x) for x in xs]
    def permit_stmt(self, xs): return Stmt("permit", (tuple(xs[0]) if xs and xs[0] is not None else (),))
    def unit_base_stmt(self, xs): return Stmt("unit_base", (tuple(xs[0]),))
    def unit_scale_stmt(self, xs):
        name, factor_expr, base = xs
        return Stmt("unit_scale", (str(name), float(factor_expr.parts[0]), str(base)))
    def currency_stmt(self, xs): return Stmt("currency", (tuple(xs[0]),))
    def record_field(self, xs): return (str(xs[0]), xs[1])
    def record_stmt(self, xs): return Stmt("record", (str(xs[0]), tuple(xs[1:])))
    def record_entry_kv(self, xs): return (str(xs[0]), xs[1])
    def record_entry_shorthand(self, xs): return (str(xs[0]), Expr("name", (str(xs[0]),)))
    def record_lit(self, xs): return Expr("record_lit", tuple(xs))
    def record_with(self, xs): return ("record_with", tuple(xs))
    def probe_stmt(self, xs): return Stmt("probe", (xs[0],))
    def expect_stmt(self, xs): return Stmt("expect", (xs[0], str(xs[1]), str(xs[2])))
    def facet(self, xs): return (str(xs[0]), str(xs[1]))
    def facet_list(self, xs): return tuple(xs)
    def fn_pure(self, xs): return ("pure", True)
    def fn_requires(self, xs): return ("requires", xs[0])
    def fn_ensures(self, xs): return ("ensures", xs[0])
    def path(self, xs): return ".".join(map(str, xs))
    def type_expr(self, xs): return (str(xs[0]), tuple(x for x in xs[1:] if x is not None))
    def params(self, xs): return [x for x in xs if x is not None]
    def type_list(self, xs): return list(xs)
    def param(self, xs): return (str(xs[0]), xs[1])
    def call_args(self, xs): return [x for x in xs if x is not None]
    def named_arg(self, xs): return ("named", str(xs[0]), xs[1])
    def pos_arg(self, xs): return xs[0]
    def number(self, xs):
        token = xs[0]
        try:
            value = float(token) if "." in token else int(token)
        except ValueError as exc:
            raise LarkError(f"Invalid numeric literal at line {token.line}, column {token.column}") from exc
        return Expr("literal", (value,))
    def string(self, xs):
        import json
        token = xs[0]
        try:
            return Expr("literal", (json.loads(token),))
        except json.JSONDecodeError as exc:
            raise LarkError(f"Invalid string literal at line {token.line}, column {token.column}: {exc.msg}") from exc
    def true(self, _): return Expr("literal", (True,))
    def false(self, _): return Expr("literal", (False,))
    def none(self, _): return Expr("literal", (None,))
    def identifier(self, xs): return Expr("name", (str(xs[0]),))
    def grouped(self, xs): return xs[0]
    def list_items(self, xs): return Expr("list", tuple(x for x in xs if x is not None))
    def list_bracket(self, xs):
        if not xs or xs[0] is None:
            return Expr("list", ())
        return xs[0]
    def record_literal(self, xs): return Expr("record", tuple(xs))
    def named_record_literal(self, xs): return Expr("named_record", (str(xs[0]), Expr("record", tuple(xs[1:]))))
    def binders(self, xs): return tuple(str(x) for x in xs if x is not None)
    def list_each(self, xs):
        value, binders, source, condition = xs
        return Expr("each", ("list", None, value, binders, source, condition))
    def dict_each(self, xs):
        key, value, binders, source, condition = xs
        return Expr("each", ("dict", key, value, binders, source, condition))
    def pair(self, xs): return (xs[0], xs[1])
    def pairs(self, xs): return [x for x in xs if x is not None]
    def dict_literal(self, xs): return Expr("dict", tuple(xs[0]) if xs and xs[0] is not None else ())
    def attribute(self, xs): return ("attr", str(xs[0]))
    def invoke(self, xs): return ("invoke", tuple(xs[0]) if xs and xs[0] is not None else ())
    def lookup(self, xs): return ("lookup", xs[0])
    def postfix(self, xs):
        base = xs[0]
        for kind, val in xs[1:]: base = Expr(kind, (base, val))
        return base
    def conditional(self, xs): return Expr("conditional", tuple(xs))
    def let_expr(self, xs): return Expr("let_expr", (str(xs[0]), xs[1], xs[2], xs[3]))
    def pipe(self, xs):
        left, right = xs
        if right.kind == "invoke":
            target, args = right.parts
            return Expr("invoke", (target, (left, *args)))
        return Expr("invoke", (right, (left,)))
    def unit_tag(self, xs): return Expr("unit_tag", (xs[0], str(xs[1])))
    def unit_convert(self, xs): return Expr("unit_convert", (xs[0], str(xs[1])))
    def case_row(self, xs):
        operator, threshold, value = xs
        return str(operator), threshold, value

    def case_table(self, xs):
        _, name, *rows, fallback = xs
        if name in {"true", "false", "none", "if", "not"}:
            raise LarkError(f"Decision table pivot '{name}' must be usable as an ordinary variable "
                            f"at line {name.line}, column {name.column}")
        pivot = Expr("name", (str(name),))
        for operator, threshold, value in reversed(rows):
            test = Expr("cmp", (pivot, operator, threshold))
            fallback = Expr("conditional", (test, value, fallback))
        return fallback

    def summary_count(self, xs):
        return "count", None, xs[0], None

    def summary_sum(self, xs):
        value, guard = xs
        return "sum", value, guard, None

    def summary_extremum(self, xs):
        reducer, value, guard, default = xs
        return str(reducer), value, guard, default

    def default_num(self, xs):
        raw = str(xs[0])
        try:
            return float(raw) if "." in raw else int(raw)
        except ValueError as exc:
            raise LarkError("summarize default exceeds the supported numeric literal size") from exc

    def default_negative_num(self, xs):
        return -self.default_num(xs)

    def summary_field(self, xs):
        label, reduction = xs
        return (str(label), *reduction)

    def summary(self, xs):
        binder, source, *fields = xs
        return Expr("summarize", (str(binder), source, tuple(fields)))

    def history_count(self, xs):
        mode, past, current, source, predicate = xs
        return Expr("history_count", (str(mode), str(past), str(current), source, predicate))

    def coalesce(self, xs): return Expr("coalesce", tuple(xs))
    def not_op(self, xs): return Expr("not", (xs[0],))
    def neg(self, xs): return Expr("neg", (xs[0],))
    def add(self, xs): return Expr("add", tuple(xs))
    def subtract(self, xs): return Expr("sub", tuple(xs))
    def multiply(self, xs): return Expr("mul", tuple(xs))
    def divide(self, xs): return Expr("div", tuple(xs))
    def modulo(self, xs): return Expr("mod", tuple(xs))
    def and_op(self, xs): return Expr("and", tuple(xs))
    def or_op(self, xs): return Expr("or", tuple(xs))
    def comparison(self, xs): return Expr("cmp", (xs[0], str(xs[1]), xs[2]))
    def foreign_stmt(self, xs):
        facets = xs[3] if len(xs) > 3 and xs[3] is not None else ()
        return Stmt("foreign", (xs[0], xs[1] or [], xs[2], facets))
    def foreign_type_stmt(self, xs): return Stmt("foreign_type", (str(xs[0]), xs[1]))
    def foreign_on_stmt(self, xs): return Stmt("foreign_on", (xs[0], xs[1] or [], xs[2], tuple(str(x) for x in xs[3:])))
    def use_stmt(self, xs): return Stmt("use", (str(xs[0]), xs[1], str(xs[2])))
    def js_use(self, xs): return Stmt("use", ("js", xs[0], str(xs[1])))
    def js_string_use(self, xs):
        import json
        return Stmt("use", ("js", json.loads(str(xs[0])), str(xs[1])))
    def go_std_use(self, xs): return Stmt("use", ("go_catalog", xs[0], str(xs[1])))
    def go_use(self, xs):
        import json
        return Stmt("use", ("go", json.loads(str(xs[0])), str(xs[1])))
    def rust_use(self, xs):
        import json
        return Stmt("use", ("rust", json.loads(str(xs[0])), str(xs[1])))
    def cs_use(self, xs):
        import json
        return Stmt("use", ("cs", json.loads(str(xs[0])), str(xs[1])))
    def adopt_stmt(self, xs): return Stmt("adopt", (str(xs[0]), str(xs[1])))
    def let_stmt(self, xs): return Stmt("let", (str(xs[0]), xs[1], xs[2]))
    def fn_stmt(self, xs):
        flags = {key: value for item in xs[3:-1] if item is not None for key, value in (item,)}
        return Stmt("fn", (str(xs[0]), xs[1] or [], xs[2], xs[-1],
                            bool(flags.get("pure", False)), flags.get("requires"), flags.get("ensures")))
    def local(self, xs): return (str(xs[0]), xs[1], xs[2])
    def fn_body(self, xs):
        *bindings, result = xs
        return Expr("locals", (tuple(bindings), result)) if bindings else result
    def next_stmt(self, xs): return Stmt("next", (str(xs[0]), xs[1], xs[2]))
    def also_args(self, xs):
        values = []
        for literal in xs:
            if literal.kind == "neg":
                number, = literal.parts
                values.append(-number.parts[0])
            else:
                values.append(literal.parts[0])
        return tuple(values)
    def also_like(self, xs): return ("like", xs[0] or ())
    def also_stmt(self, xs):
        like = xs[2][1] if xs[2] is not None else None
        return Stmt("also", (str(xs[0]), xs[1] or (), tuple(xs[3] or ()), like))
    def domain_stmt(self, xs): return Stmt("domain", (str(xs[0]), xs[1]))
    def group_stmt(self, xs): return Stmt("group", (str(xs[0]), str(xs[1]), xs[2]))
    def know_stmt(self, xs): return Stmt("know", (str(xs[0]),))
    def unit(self, xs): return (str(xs[0]), None if xs[1] is None else str(xs[1]))
    def quantity(self, xs): return Expr("quantity", (xs[0].parts[0], xs[1]))
    def convert(self, xs): return Expr("convert", (xs[0], xs[1]))
    def membership(self, xs):
        container = xs[1]
        if isinstance(container, Expr) and container.kind == "name":
            return Expr("member", (xs[0], container.parts[0]))  # a group, or a collection by name
        return Expr("contains", (xs[0], container))
    def learned_stmt(self, xs):
        return Stmt("learn", (str(xs[0]), xs[1] or [], xs[2], xs[3] is not None))
    def quantity_value(self, xs): return ("quantity", xs[0].parts[0], xs[1])
    def example_args(self, xs): return tuple(self._example_value(x) for x in xs)
    def _example_value(self, node):
        if isinstance(node, tuple) and node and node[0] == "quantity":
            return Quantity(node[1], node[2])
        return self.also_args([node])[0]
    def example_stmt(self, xs):
        name, arguments, operator, value, tolerance, previous = xs
        if str(operator) != "==":
            raise LarkError(f"An example states one result with ==, found {operator} "
                            f"at line {operator.line}, column {operator.column}")
        optional = lambda node: None if node is None else self._example_value(node)
        return Stmt("example", (str(name), arguments or (), self._example_value(value), optional(previous),
                                previous is not None, optional(tolerance)))
    def print_stmt(self, xs): return Stmt("print", (xs[0],))
    def assert_stmt(self, xs): return Stmt("assert", (xs[0],))
    def variant_named_field(self, xs): return (str(xs[0]), xs[1])
    def variant_pos_field(self, xs): return (None, xs[0])
    def variant_fields(self, xs): return tuple(x for x in xs if x is not None)
    def enum_variant(self, xs):
        vname = str(xs[0])
        vfields = xs[1] if len(xs) > 1 and xs[1] is not None else ()
        return (vname, vfields)
    def enum_stmt(self, xs): return Stmt("enum", (str(xs[0]), tuple(xs[1:])))
    def style_prop(self, xs): return (str(xs[0]), xs[1])
    def style_stmt(self, xs):
        name = str(xs[0])
        parent = str(xs[1]) if xs[1] is not None else None
        return Stmt("style", (name, parent, tuple(xs[2:])))
    def state_field(self, xs): return (str(xs[0]), xs[1], xs[2])
    def state_stmt(self, xs): return Stmt("state", (tuple(xs),))
    def state_assign(self, xs): return (str(xs[0]), xs[1])
    def action_stmt(self, xs):
        name = str(xs[0])
        params = xs[1] or []
        return Stmt("action", (name, params, tuple(xs[2:])))
    def view_stmt(self, xs):
        name = str(xs[0])
        params = xs[1] or []
        return Stmt("view", (name, params, xs[2]))
    def import_stmt(self, xs):
        import json
        return Stmt("import_b", (json.loads(str(xs[0])), str(xs[1])))
    def match_binders(self, xs): return tuple(str(x) for x in xs if x is not None)
    def match_pattern(self, xs):
        pat = str(xs[0])
        binders = xs[1] if len(xs) > 1 and xs[1] is not None else ()
        return (pat, binders)
    def match_arm(self, xs): return (xs[0], xs[1])
    def match_expr(self, xs): return Expr("match", (xs[0], tuple(xs[1:])))

_GRAMMAR = resources.files("b_lang").joinpath("syntax.lark").read_text()


# `as` tags a scalar with a declared unit; physical quantities use `as` to
# extract a measurement. The tag binds tightly (e.g. `x + 2 as ticks`).
_TAG_POSITIONS = ContextVar("b_unit_tag_positions", default=frozenset())
_UNIT_DECL = re.compile(r"^[ \t]*(?:unit|currency)[ \t]+([^=\r\n]+)", re.M)
_IMPORT_ALIAS = re.compile(r'^[ \t]*import[ \t]+"[^"]+"[ \t]+as[ \t]+([^\W\d]\w*)', re.M)
_AS_TARGET = re.compile(r'"(?:\\.|[^"\\])*"|\bas[ \t]+([^\W\d]\w*(?:\.[^\W\d]\w*)?)')


class _SourceParser(Lark):
    def parse(self, text, *args, **kwargs):
        declared = {name.strip() for names in _UNIT_DECL.findall(text) for name in names.split(",")}
        imported_aliases = set(_IMPORT_ALIAS.findall(text))
        from .types import BUILTIN_SEMANTIC_UNITS, BUILTIN_VISUAL_UNITS
        declared.update(BUILTIN_SEMANTIC_UNITS)
        declared.update(BUILTIN_VISUAL_UNITS - {"ms"})
        tags = set()
        for match in _AS_TARGET.finditer(text):
            target = match[1]
            if not target:
                continue
            line = text[text.rfind("\n", 0, match.start()) + 1:match.start()].lstrip()
            if re.match(r"(?:use|adopt|import)\s", line) or re.match(r"[ \t]+per\b", text[match.end():]):
                continue
            is_ms_scalar = (target == "ms" and re.search(r"(?:^|[\s(\[,:])-?\d+(?:\.\d+)?[ \t]*$", line) is not None)
            is_imported_unit = ("." in target and target.split(".", 1)[0] in imported_aliases)
            if target in declared or is_ms_scalar or is_imported_unit:
                tags.add(match.start())
        token = _TAG_POSITIONS.set(tags)
        try:
            return super().parse(text, *args, **kwargs)
        finally:
            _TAG_POSITIONS.reset(token)


class _JoinLines:
    """Python's implicit line joining: a newline inside () or [] continues the line.

    Braces keep their newlines, because records, decision tables and summaries
    use a newline as a separator between their entries.
    """
    always_accept = ("_NL", "AS")

    def process(self, stream):
        stack = []
        for token in stream:
            kind = token.type
            if kind == "AS" and token.start_pos in _TAG_POSITIONS.get():
                token = Token.new_borrow_pos("_TAG_AS", token.value, token)
            if kind in ("LPAR", "LSQB", "LBRACE"):
                stack.append(kind)
            elif kind in ("RPAR", "RSQB", "RBRACE") and stack:
                stack.pop()
            elif kind == "_NL" and stack and stack[-1] in ("LPAR", "LSQB"):
                continue
            yield token


def _source_parser(positioned=False):
    from .parser_tables import load_tables, PARSER_OPTIONS
    postlex = _JoinLines()
    parser = load_tables(_SourceParser, _GRAMMAR, postlex, positioned, resources.files("b_lang"))
    if parser is not None:
        return parser
    return _SourceParser(_GRAMMAR, **PARSER_OPTIONS, propagate_positions=positioned, postlex=postlex)


_PARSER = _source_parser()


@cache
def positioned_parser():
    """Only source-rewriting callers need token offsets."""
    return _source_parser(positioned=True)


_CONTINUED = re.compile(r"\r?\n[ \t]*(?=then\b|else\b(?![ \t]*=>)|and\b|or\b|\|>|\?\?|\+|\*|/)")


def parser_input(source: str) -> str:
    # Preserve character offsets for source rewriters, including CRLF pairs.
    if "\r" in source:
        source = re.sub(r"\r(?!\n)", "\n", source)
    # A line starting with `then`, `else` (not a `cases` fallback `else =>`), or a
    # binary continuation operator (`and`, `or`, `|>`, `??`, `+`, `*`, `/`) continues
    # the expression above it. Same-length spaces preserve every character offset.
    source = _CONTINUED.sub(lambda m: " " * len(m.group(0)), source)
    return source + ("\n" if source and not source.endswith("\n") else "")


def parse(source: str) -> list[Stmt]:
    try:
        tree = _PARSER.parse(parser_input(source))
    except UnexpectedCharacters as error:
        if error.char == "#":
            raise LarkError(f"Free-form # comments were removed in B 0.14 (line {error.line}, "
                            f"column {error.column}). Run 'b migrate-comments FILE' to print migrated source.") from error
        raise
    except UnexpectedToken as error:
        if error.token.type == "RBRACE" and (
            "_ROW_SEMI" in error.accepts or {"COMP", "ELSE"} <= error.accepts
        ):
            raise LarkError(f"Expected a final 'else => result' row before '}}' "
                            f"at line {error.line}, column {error.column}") from error
        raise
    for token in tree.scan_values(lambda t: getattr(t, "type", None) == "NAME"):
        if not token.isidentifier() or unicodedata.normalize("NFKC", token) != token:
            raise LarkError(f"Name {str(token)!r} at line {token.line} is not in normalized form; "
                            "write it with ordinary letters")
    try:
        return ToModel().transform(tree)
    except VisitError as error:
        if isinstance(error.orig_exc, (LarkError, RecursionError)):
            raise error.orig_exc from error
        raise
