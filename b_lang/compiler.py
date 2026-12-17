"""B compiler: parse, check and lower BIR for Python or JavaScript.

The checker never evaluates B source or foreign implementations. Foreign
signatures are assumptions, not proofs. Units, currencies, records and semantic
facets are enforced statically before execution.
"""
from __future__ import annotations

import ast
import math
import operator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from lark.exceptions import LarkError

from .also import additional_cases, extend_predicate
from .composition import Analysis, analyze
from .contracts import validate_predicate, constant as contract_constant, restrict as contract_restrict, verify as verify_post
from .effects import ALLOWED as ALLOWED_EFFECTS, expression_effects, statement_effects
from .discovery import inspect_python
from .adoption import adopt_python
from .gometa import go_bindings, go_semantics
from .handoff import Handoff, materialize, validate_rewrite
from .history import history_plan
from .interop import ForeignCatalog
from . import jsmeta
from .ir import (
    ActionDef, EnumDef, EnumVariantDef, ExprIR, ProgramIR, RecordDef,
    StateVarDef, StmtIR, StyleDef, ViewDef,
)
from .lowering import PythonLowerer
from .optimizer import optimize
from .model import Expr, Stmt, parse
from .netmeta import net_bindings
from .rsmeta import rs_bindings, rs_semantics
from .types import (
    Type, BError, INT, FLOAT, BOOL, TEXT, NONE, ANY, MODULE,
    COLOR, STYLE, VIEW, SVG_NODE, ACTION,
    ATTRIBUTES, BUILTIN_SEMANTIC_UNITS, BUILTIN_VISUAL_UNITS,
    Signature, Overloads, Binding, action_type, assignable,
    base_numeric, dim_of, from_syntax, is_dim_float, is_dim_int, is_dim_numeric,
    is_numeric, is_struct_record, struct_fields, struct_record,
    unify, needs_dynamic_guard, needs_numeric_widening, option,
    supports_ordering, with_dim,
    record_fields, record_type, KNOWN,
)
from .web_check import audit_view_contrast, check_style_decl, check_ui_call
from .web_types import contrast_ratio as wcag_contrast_ratio, parse_hex_color, validate_rgb

NOT_CONST = object()
# Set in the isolated frozen reader before checking 0.38 source.
USE_NEW_WORDS = False
NUMERIC = (INT, FLOAT)
JS_MAX_SAFE_INT = 2**53 - 1
CORE_WORDS = frozenset({"len", "sorted", "keys", "values", "text", "join",
                        "round", "sum", "min", "max", "abs", "read_line", "to_json",
                        "upper", "lower", "trim", "range", "ceil", "floor"})


def _narrowed(test: Expr, scope: dict, outcome: bool) -> dict:
    """Names a test proves are not none: `x != none` when true, `x == none` when false.

    `a and b` proves both when true, `a or b` proves both when false, and
    `not t` swaps the outcome. Only plain names with an Option type narrow.
    """
    proven: set[str] = set()

    def visit(node, when):
        if node.kind == "not":
            visit(node.parts[0], not when)
        elif node.kind == "and" and when or node.kind == "or" and not when:
            visit(node.parts[0], when)
            visit(node.parts[1], when)
        elif node.kind == "cmp":
            left, op, right = node.parts
            for a, b in ((left, right), (right, left)):
                if (a.kind == "name" and b.kind == "literal" and b.parts[0] is None
                        and (op == "!=" and when or op == "==" and not when)):
                    proven.add(a.parts[0])

    visit(test, outcome)
    narrowed = None
    for name in proven:
        symbol = scope.get(name)
        if symbol is not None and symbol.type.name == "Option" and symbol.signature is None:
            narrowed = narrowed or dict(scope)
            narrowed[name] = Symbol(symbol.type.args[0])
    return narrowed or scope


OPS = {"add": operator.add, "sub": operator.sub, "mul": operator.mul,
       "div": operator.truediv, "mod": operator.mod}
CMP = {"==": operator.eq, "!=": operator.ne, "<": operator.lt,
       ">": operator.gt, "<=": operator.le, ">=": operator.ge}


@dataclass
class Value:
    type: Type
    node: ExprIR
    constant: Any = NOT_CONST
    known_fields: dict[str, Type] | None = None


@dataclass
class Diagnostic:
    level: str
    code: str
    message: str


@dataclass
class Compiled:
    source: str
    code: Any
    diagnostics: list[Diagnostic]
    assumptions: list[str]
    ir: ProgramIR
    optimized_ir: ProgramIR
    folds: int
    analysis: Analysis
    handoff: Handoff | None = None
    pending_analysis: Analysis | None = None


@dataclass
class Symbol:
    type: Type
    foreign: str | None = None
    signature: Binding | None = None
    constant: Any = NOT_CONST
    effects: frozenset[str] | None = frozenset()
    requires: ExprIR | None = None
    parameter_names: tuple[str, ...] = ()
    is_record: bool = False
    record_name: str | None = None
    known_fields: dict[str, Type] | None = None
    enum_name: str | None = None
    is_state: bool = False
    action_params: tuple[Type, ...] | None = None
    is_view: bool = False
    b_module: dict[str, "Symbol"] | None = None
    internal_name: str | None = None


class Compiler:
    def __init__(self, *, base_dir: Path | None = None, loading: frozenset[Path] = frozenset()):
        self.symbols: dict[str, Symbol] = {}
        self.diagnostics: list[Diagnostic] = []
        self.assumptions: list[str] = []
        self.registry = ForeignCatalog()
        self.registry.add_net_registry(net_bindings())
        self.registry.add_go_registry(go_bindings(), go_semantics())
        self.registry.add_rs_registry(rs_bindings(), rs_semantics())
        self.used_foreign: set[str] = set()
        self.permitted_effects: tuple[str, ...] | None = None
        self.started_statements = False
        self.additional_cases: dict[str, list[tuple]] = {}
        self.original_rules: dict = {}
        self.learned: dict = {}
        self.opaque: set[str] = set()
        self.units: dict[str, tuple[str, float]] = {}
        self.currencies: set[str] = set()
        self.records: dict[str, RecordDef] = {}
        self.enums: dict[str, EnumDef] = {}
        self.styles: dict[str, StyleDef] = {}
        self.style_meta: dict[str, dict[str, Any]] = {}
        self.state_vars: dict[str, StateVarDef] = {}
        self.actions: dict[str, ActionDef] = {}
        self.views: dict[str, ViewDef] = {}
        self.type_aliases: dict[str, Type] = {}
        self.imported_stmts: list[StmtIR] = []
        self.base_dir: Path | None = base_dir
        self.loading: frozenset[Path] = loading
        self.probes: list[ExprIR] = []

    def _declared_dims(self) -> set[str]:
        return set(self.units) | self.currencies | set(BUILTIN_SEMANTIC_UNITS)

    def _all_dims(self) -> set[str]:
        return self._declared_dims() | set(BUILTIN_VISUAL_UNITS)

    def _resolve_type_node(self, node):
        name, raw_args = node
        if name in self.type_aliases and not raw_args:
            aliased = self.type_aliases[name]
            if is_dim_numeric(aliased):
                return (aliased.name, ((aliased.args[0].name, ()),))
            return (aliased.name, ())
        return (name, tuple(self._resolve_type_node(a) for a in raw_args))

    def _parse_type(self, node) -> Type:
        return from_syntax(
            self._resolve_type_node(node),
            units=self._all_dims(),
            records=self.records.keys(),
            opaque=self.opaque,
            enums=self.enums.keys(),
        )

    def _mismatch_code(self, actual: Type, expected: Type) -> str:
        da, de = dim_of(actual), dim_of(expected)
        if da in self.currencies or de in self.currencies:
            return "E_CURRENCY"
        if da is not None or de is not None:
            return "E_UNIT"
        if actual.name == "List" and expected.name == "List":
            return self._mismatch_code(actual.args[0], expected.args[0])
        if actual.name == "Option" and expected.name == "Option":
            return self._mismatch_code(actual.args[0], expected.args[0])
        return "E_TYPE"

    def warn(self, code: str, message: str):
        d = Diagnostic("warning", code, message)
        if d not in self.diagnostics:
            self.diagnostics.append(d)

    @staticmethod
    def val(typ: Type, op: str, *parts: ExprIR, constant: Any = NOT_CONST,
            data: Any = None, foreign: str | None = None) -> Value:
        return Value(typ, ExprIR(op, typ, tuple(parts), data, foreign), constant)

    @staticmethod
    def guard(node: ExprIR, typ: Type) -> ExprIR:
        return ExprIR("guard", typ, (node,))

    def _widen(self, value: Value, wanted: Type) -> Value:
        if self._structural_target(value.type, wanted) != wanted:
            return Value(wanted, self.guard(value.node, wanted))
        if not needs_numeric_widening(value.type, wanted):
            return value
        scalar = wanted.args[0] if wanted.name == "Option" else wanted
        known = (None if value.constant is None and wanted.name == "Option"
                 else self._at_runtime_constant(value.constant, scalar))
        return Value(wanted, self.guard(value.node, wanted), known)

    def _structural_target(self, actual: Type, expected: Type) -> Type:
        """Check anonymous record literals against named fields, including nested lists."""
        if expected.name == "Option" and actual.name != "Option":
            return Type("Option", (self._structural_target(actual, expected.args[0]),))
        if actual.name == "Record":
            if expected.name in self.records:
                fields = self.records[expected.name].fields
            elif expected.name == "Record":
                fields = struct_fields(expected)
            else:
                return expected
            have = record_fields(actual)
            return record_type([(n, self._structural_target(have[n], t) if n in have else t)
                                for n, t in fields])
        if actual.name == expected.name and actual.name in ("List", "Dict", "Option"):
            return Type(expected.name, tuple(self._structural_target(a, b) for a, b in zip(actual.args, expected.args)))
        return expected

    def _common_type(self, left: Type, right: Type) -> Type:
        # An anonymous record can fill a named slot when its fields fit.
        # Two distinct named records retain their identities.
        for source, target in ((left, right), (right, left)):
            shape = self._structural_target(source, target)
            if shape != target and assignable(source, shape):
                return target
        return unify(left, right)

    def _check_type(self, value: Value, expected: Type, context: str):
        wanted = expected
        if not assignable(value.type, expected):
            wanted = self._structural_target(value.type, expected)
            if not assignable(value.type, wanted):
                code = self._mismatch_code(value.type, expected)
                raise BError(code, f"{context}: expected {wanted}, got {value.type}")
        empty = value.node.op in ("list", "dict") and not value.node.operands
        if empty and expected.name in ("List", "Dict"):
            return  # an empty literal belongs to every List[T] and Dict[K, V]
        if needs_dynamic_guard(value.type, wanted):
            self.warn("W_DYNAMIC_TYPE", f"{context} comes from an untyped boundary; checked at runtime")
            value.node = self.guard(value.node, expected)

    def _new(self, name: str, symbol: Symbol):
        if name.startswith("_b_"):
            raise BError("E_NAME", "Names starting _b_ are reserved for the B runtime")
        if name in self.symbols:
            raise BError("E_NAME", f"Redefinition of {name}")
        self.symbols[name] = symbol

    @staticmethod
    def _at_runtime_constant(value: Any, wanted: Type) -> Any:
        if value is NOT_CONST:
            return NOT_CONST
        if (wanted == INT or is_dim_int(wanted)) and type(value) is int:
            return value
        if wanted == BOOL and type(value) is bool:
            return value
        if wanted == TEXT and type(value) is str:
            return value
        if (wanted == FLOAT or is_dim_float(wanted)) and type(value) in (int, float):
            try:
                converted = float(value)
                return converted if math.isfinite(converted) else NOT_CONST
            except (OverflowError, ValueError):
                return NOT_CONST
        if wanted == COLOR and isinstance(value, tuple) and len(value) == 4:
            return value
        if wanted == STYLE and isinstance(value, dict):
            return value
        return NOT_CONST

    @staticmethod
    def _const_op(fn, *args):
        if any(v is NOT_CONST for v in args):
            return NOT_CONST
        try:
            return fn(*args)
        except ZeroDivisionError:
            raise BError("E_DIV_ZERO", "Division by zero is guaranteed")
        except (ValueError, TypeError, OverflowError):
            return NOT_CONST

    def _resolve_binding(self, binding: Binding, values: list[Value], target: str) -> Signature:
        if isinstance(binding, Signature):
            return binding
        arities = [sig for sig in binding.options if sig.required <= len(values) <= len(sig.params)]
        if not arities:
            raise BError("E_ARITY", f"No overload of {target} accepts {len(values)} arguments")
        candidates = [sig for sig in arities if all(
            assignable(v.type, t) for v, t in zip(values, sig.params))]
        if not candidates:
            options = "; ".join("(" + ", ".join(map(str, sig.params)) + ")" for sig in arities)
            raise BError("E_TYPE", f"No overload of {target} matches argument types; choices: {options}")
        if len(candidates) == 1:
            return candidates[0]
        exact = [sig for sig in candidates if all(v.type == t for v, t in zip(values, sig.params))]
        if len(exact) == 1:
            return exact[0]
        if len(set(candidates)) == 1:
            return candidates[0]
        raise BError("E_OVERLOAD_AMBIGUOUS", f"Ambiguous overload of {target}; annotate or narrow arguments")

    def _foreign_on(self, path, params, result, names):
        """`foreign m.f(T) -> Option[R] on E`: the call gives none when f raises E.

        The declaration restates f's signature with an Option result. If B already
        read f's signature from the relative, the parameters and R must match it."""
        parts = path.split(".")
        sym = self.symbols.get(parts[0])
        if len(parts) < 2 or not sym or sym.type != MODULE or not sym.foreign:
            raise BError("E_FOREIGN", f"{parts[0]} must be an imported foreign module")
        if not sym.foreign.startswith(("py:", "go:", "rust:", "cs:")):
            raise BError("E_FOREIGN", "'on' catches Python exceptions and Go or Rust errors; npm and .NET errors are not mapped yet")
        if sym.foreign.startswith(("go:", "rust:", "cs:")) and names != ("error",):
            raise BError("E_FOREIGN", "A Go, Rust or C# function's failure is caught as 'on error'")
        declared = self._parse_type(result)
        if declared.name != "Option":
            raise BError("E_FOREIGN", f"A call that can fail gives an Option: write -> Option[{declared}] on {', '.join(names)}")
        inner = Signature(tuple(self._parse_type(t) for t in params), declared.args[0])
        fullname = sym.foreign + "." + ".".join(parts[1:])
        if fullname in self.catching:
            raise BError("E_FOREIGN", f"{path} is declared twice")
        existing = self.registry.lookup(fullname)
        if existing:
            known = existing.binding
            if not isinstance(known, Signature) or not known.supports_declaration(inner):
                raise BError("E_FOREIGN", f"{path} is known as ({', '.join(map(str, getattr(known, 'params', ())))}) -> "
                             f"{getattr(known, 'result', '?')}; restate it as that signature with an Option result")
        else:
            if any(t in (NONE, MODULE) for t in (*inner.params, inner.result)):
                raise BError("E_TYPE", "Foreign signatures cannot use internal None or Module types")
            self.registry.add(fullname, inner, "user-declaration")
        self.catching[fullname] = tuple(names)
        self.assumptions.append(f"{fullname} gives none on {', '.join(names)}: declared, not proved")
        return StmtIR("foreign", target=fullname)

    def _foreign_path(self, ex: Expr, scope: dict[str, Symbol]) -> str | None:
        if ex.kind == "name":
            sym = scope.get(ex.parts[0])
            return sym.foreign if sym else None
        if ex.kind == "attr":
            base = self._foreign_path(ex.parts[0], scope)
            return f"{base}.{ex.parts[1]}" if base else None
        return None

    def _list_scope(self, operation: str, source: Expr, scope: dict[str, Symbol],
                    *binders: str) -> tuple[Value, dict[str, Symbol]]:
        collection = self.infer(source, scope)
        if collection.type.name != "List":
            raise BError("E_TYPE", f"{operation} needs a List[T] source, got {collection.type}")
        elements = scope.copy()
        for name in binders:
            if name in elements or name.startswith("_b_") or name in {"true", "false", "none", "if", "not"}:
                raise BError("E_NAME", f"{operation} cannot bind {name}: name is already in scope or reserved")
            elements[name] = Symbol(collection.type.args[0])
        return collection, elements

    def _core_word(self, word: str, args: list[Value]) -> Value:
        """A few words almost every program needs, typed generically, run by Python's builtins."""
        arity = {"join": (2,), "round": (1, 2), "min": (1, 2), "max": (1, 2), "read_line": (0,)}.get(word, (1,))
        if len(args) not in arity:
            expected = " or ".join(map(str, arity))
            raise BError("E_ARITY", f"{word} takes {expected} argument{'s' if max(arity) != 1 else ''}, got {len(args)}")
        if word == "read_line":
            return self.val(TEXT, "core", data=word)
        first = args[0]
        if word == "to_json":
            if first.type == ANY or first.type.name in ("Function", "Module"):
                raise BError("E_TYPE", f"to_json needs a typed value, got {first.type}")
            return self.val(TEXT, "core", first.node, data=word)
        numeric = first.type in (INT, FLOAT)
        if word == "round":
            if not numeric or (len(args) == 2 and args[1].type != INT):
                raise BError("E_TYPE", "round needs a number and an optional Int of decimals")
            return self.val(INT if len(args) == 1 else FLOAT, "core", *(a.node for a in args), data=word)
        if word == "abs":
            if not is_numeric(first.type):
                raise BError("E_TYPE", f"abs needs a number, got {first.type}")
            return self.val(first.type, "builtin", first.node, data=word,
                            constant=self._const_op(abs, first.constant))
        if word == "sum":
            if first.type.name != "List" or first.type.args[0] not in (INT, FLOAT):
                raise BError("E_TYPE", f"sum needs a List of Int or Float, got {first.type}")
            return self.val(first.type.args[0], "core", first.node, data=word)
        if word in ("min", "max"):
            if len(args) == 2:
                typ = self._common_type(first.type, args[1].type)
                if not supports_ordering(typ) or typ == ANY:
                    raise BError("E_TYPE", f"{word} of two values needs two Int, Float or Text values")
                return self.val(typ, "core", *(self._widen(a, typ).node for a in args), data=word)
            if first.type.name != "List" or not supports_ordering(first.type.args[0]):
                raise BError("E_TYPE", f"{word} needs a List of Int, Float or Text, got {first.type}")
            return self.val(option(first.type.args[0]), "core", first.node, data=word + "_of")
        kind = first.type.name
        if word == "len":
            if kind not in ("List", "Dict") and first.type != TEXT:
                raise BError("E_TYPE", f"len needs a List, Dict or Text, got {first.type}")
            result = INT
        elif word == "sorted":
            if kind != "List" or not supports_ordering(first.type.args[0]):
                raise BError("E_TYPE", f"sorted needs a List of Int, Float or Text, got {first.type}")
            result = first.type
        elif word in ("keys", "values"):
            if kind != "Dict":
                raise BError("E_TYPE", f"{word} needs a Dict[Text, T], got {first.type}")
            result = Type("List", (TEXT,)) if word == "keys" else Type("List", (first.type.args[1],))
        elif word == "range":
            if first.type != INT:
                raise BError("E_TYPE", f"range needs an Int, got {first.type}")
            result = Type("List", (INT,))
        elif word in ("ceil", "floor"):
            if first.type not in (INT, FLOAT):
                raise BError("E_TYPE", f"{word} needs a number, got {first.type}")
            result = INT
        elif word in ("upper", "lower", "trim"):
            if first.type != TEXT:
                raise BError("E_TYPE", f"{word} needs a Text, got {first.type}")
            result = TEXT
        elif word == "text":
            if first.type not in (INT, FLOAT, TEXT, BOOL, ANY):
                raise BError("E_TYPE", f"text needs an Int, Float, Text or Bool, got {first.type}")
            result = TEXT
        else:  # join
            if first.type != Type("List", (TEXT,)) or args[1].type != TEXT:
                raise BError("E_TYPE", "join needs a List[Text] and a Text separator")
            result = TEXT
        return self.val(result, "core", *(a.node for a in args), data=word)

    def _each(self, ex: Expr, scope: dict[str, Symbol], expected_type: Type | None = None) -> Value:
        """[value for x in xs where c] and {key: value for k, v in d where c}."""
        shape, raw_key, raw_value, binders, source, raw_condition = ex.parts
        collection = self.infer(source, scope)
        kind = collection.type.name
        if kind == "List":
            if len(binders) != 1:
                raise BError("E_TYPE", "A list gives one name per item: for x in xs")
            types = [collection.type.args[0]]
        elif kind == "Dict":
            types = [TEXT, collection.type.args[1]][:len(binders)]
        elif collection.type == ANY:
            types = [ANY] * len(binders)
            self.warn("W_DYNAMIC_TYPE", "A collection from an untyped boundary is checked at runtime")
        else:
            raise BError("E_TYPE", f"for needs a List[T] or Dict[Text, T], got {collection.type}")
        if len(set(binders)) != len(binders):
            raise BError("E_NAME", "for needs two different names")
        elements = scope.copy()
        for name, typ in zip(binders, types):
            if name in elements or name.startswith("_b_") or name in {"true", "false", "none", "if", "not"}:
                raise BError("E_NAME", f"for cannot bind {name}: name is already in scope or reserved")
            elements[name] = Symbol(typ)
        operands = [collection.node]
        condition = None
        if raw_condition is not None:
            condition = self.infer(raw_condition, elements)
            self._check_type(condition, BOOL, "where")
            elements = _narrowed(raw_condition, elements, True)
        if raw_key is not None:
            key = self.infer(raw_key, elements)
            self._check_type(key, TEXT, "dictionary key")
            operands.append(key.node)
        val_expected = expected_type.args[0] if (shape == "list" and expected_type and expected_type.name == "List") else None
        value = self.infer(raw_value, elements, expected_type=val_expected)
        operands.append(value.node)
        if condition is not None:
            operands.append(condition.node)
        if shape == "list" and kind == "List":
            return self.val(Type("List", (value.type,)), "list_comp", *operands, data=binders[0])
        result = Type("List", (value.type,)) if shape == "list" else Type("Dict", (TEXT, value.type))
        return self.val(result, "each", *operands,
                        data={"shape": shape, "binders": binders, "source": kind,
                              "condition": raw_condition is not None})

    def _summarize(self, ex: Expr, scope: dict[str, Symbol]) -> Value:
        binder, source, fields = ex.parts
        collection, elements = self._list_scope("summarize", source, scope, binder)
        operands = [collection.node]
        reductions = []
        labels = set()
        named_fields: list[tuple[str, Type]] = []
        for label, reducer, raw_value, raw_guard, default in fields:
            if label in labels:
                raise BError("E_NAME", f"Duplicate summarize field {label}")
            labels.add(label)
            guard_index = value_index = None
            if raw_guard is not None:
                guard = self.infer(raw_guard, elements)
                self._check_type(guard, BOOL, f"summarize {label} filter")
                guard_index = len(operands)
                operands.append(guard.node)
            if raw_value is not None:
                value = self.infer(raw_value, elements)
                if not (is_numeric(value.type) or value.type == ANY):
                    raise BError("E_TYPE", f"summarize {label} value: expected numeric type, got {value.type}")
                if value.type == ANY:
                    self._check_type(value, INT, f"summarize {label} value")
                    ftype = INT
                else:
                    ftype = value.type
                if reducer in ("min", "max"):
                    if (ftype == INT or is_dim_int(ftype)) and type(default) is float:
                        raise BError("E_TYPE", f"summarize {label} default: expected Int, got Float")
                    if (ftype == FLOAT or is_dim_float(ftype)) and type(default) is int:
                        default = float(default)
                value_index = len(operands)
                operands.append(value.node)
                named_fields.append((label, ftype))
            else:
                named_fields.append((label, INT))
            reductions.append((label, reducer, value_index, guard_index, default))
        field_types = [ft for _, ft in named_fields]
        if len(set(field_types)) == 1:
            result_type = Type("Dict", (TEXT, field_types[0]))
            res = self.val(result_type, "summarize", *operands,
                           data={"binder": binder, "fields": tuple(reductions)})
            res.known_fields = dict(named_fields)
            return res
        result_type = struct_record(named_fields)
        return self.val(result_type, "summarize", *operands,
                        data={"binder": binder, "fields": tuple(reductions)})

    def _infer_builtin(self, name: str, raw_args: tuple[Expr, ...], symbols: dict[str, Symbol],
                       expected_type: Type | None = None, *, canonical: bool = False) -> Value | None:
        if not canonical and name in symbols:
            return None
        if name == "from_json":
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"from_json expects 1 argument, got {len(raw_args)}")
            txt = self.infer(raw_args[0], symbols)
            self._check_type(txt, TEXT, "argument 1 to from_json")
            target = expected_type if expected_type is not None else ANY
            return self.val(target, "builtin_from_json", txt.node, data=str(target))
        if name == "stdin_text":
            if raw_args:
                raise BError("E_ARITY", f"stdin_text expects 0 arguments, got {len(raw_args)}")
            return self.val(TEXT, "builtin", data="stdin_text")
        if name == "json_encode":
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"json_encode expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            return self.val(TEXT, "builtin", v.node, data="json_encode")
        if name == "len":
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"len expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            if v.type not in (TEXT, ANY) and v.type.name not in ("List", "Dict"):
                raise BError("E_TYPE", f"len expects Text, List or Dict, got {v.type}")
            const = len(v.constant) if isinstance(v.constant, (str, list)) else NOT_CONST
            return self.val(INT, "builtin", v.node, data="len", constant=const)
        if name == "abs":
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"abs expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            if not is_numeric(v.type):
                raise BError("E_TYPE", f"abs expects numeric value, got {v.type}")
            return self.val(v.type, "builtin", v.node, data="abs",
                            constant=self._const_op(abs, v.constant))
        if name in ("min", "max"):
            if len(raw_args) != 2:
                raise BError("E_ARITY", f"{name} expects 2 arguments, got {len(raw_args)}")
            a, b = self.infer(raw_args[0], symbols), self.infer(raw_args[1], symbols)
            if not (is_numeric(a.type) and is_numeric(b.type)):
                raise BError("E_TYPE", f"{name} expects numeric values, got {a.type} and {b.type}")
            if dim_of(a.type) != dim_of(b.type):
                raise BError(self._mismatch_code(a.type, b.type), f"{name} cannot mix {a.type} and {b.type}")
            res_t = self._common_type(a.type, b.type)
            fn = min if name == "min" else max
            return self.val(res_t, "builtin", a.node, b.node, data=name,
                            constant=self._const_op(fn, a.constant, b.constant))
        if name in ("round_even", "round_away"):
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"{name} expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            self._check_type(v, FLOAT, f"argument 1 to {name}")
            return self.val(INT, "builtin", v.node, data=name)
        if name in ("div_euclid", "rem_euclid", "rem_trunc"):
            if len(raw_args) != 2:
                raise BError("E_ARITY", f"{name} expects 2 arguments, got {len(raw_args)}")
            a, b = self.infer(raw_args[0], symbols), self.infer(raw_args[1], symbols)
            self._check_type(a, INT, f"argument 1 to {name}")
            self._check_type(b, INT, f"argument 2 to {name}")
            if b.constant == 0:
                raise BError("E_DIV_ZERO", "Division by zero is guaranteed")
            return self.val(INT, "builtin", a.node, b.node, data=name)
        if name == "scalar":
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"scalar expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            if not is_numeric(v.type):
                raise BError("E_TYPE", f"scalar expects numeric value, got {v.type}")
            return self.val(base_numeric(v.type), "builtin", v.node, data="scalar", constant=v.constant)
        if name == "to_text":
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"to_text expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            return self.val(TEXT, "builtin", v.node, data="to_text")
        if name in ("to_float", "to_int"):
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"{name} expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            if v.type != TEXT:
                self._check_type(v, FLOAT, f"argument 1 to {name}")
            return self.val(FLOAT if name == "to_float" else INT, "builtin", v.node, data=name)
        if name == "to_fixed":
            if len(raw_args) != 2:
                raise BError("E_ARITY", f"to_fixed expects 2 arguments, got {len(raw_args)}")
            v, d = self.infer(raw_args[0], symbols), self.infer(raw_args[1], symbols)
            if not is_numeric(v.type):
                raise BError("E_TYPE", f"argument 1 to to_fixed: expected numeric value, got {v.type}")
            self._check_type(d, INT, "argument 2 to to_fixed")
            if type(d.constant) is int and d.constant < 0:
                raise BError("E_TYPE", "to_fixed decimals must be >= 0")
            const = f"{float(v.constant):.{d.constant}f}" if isinstance(v.constant, (int, float)) and type(v.constant) is not bool and type(d.constant) is int else NOT_CONST
            return self.val(TEXT, "builtin", v.node, d.node, data="to_fixed", constant=const)
        if name == "hex":
            if len(raw_args) != 1:
                raise BError("E_ARITY", f"hex expects 1 argument, got {len(raw_args)}")
            v = self.infer(raw_args[0], symbols)
            self._check_type(v, TEXT, "argument 1 to hex")
            const = parse_hex_color(v.constant) if type(v.constant) is str else NOT_CONST
            return self.val(COLOR, "builtin", v.node, data="hex", constant=const)
        if name == "rgb":
            if len(raw_args) != 3:
                raise BError("E_ARITY", f"rgb expects 3 arguments, got {len(raw_args)}")
            vals = [self.infer(a, symbols) for a in raw_args]
            for idx, v in enumerate(vals, start=1):
                self._check_type(v, INT, f"argument {idx} to rgb")
            const = validate_rgb(*(v.constant for v in vals)) if all(type(v.constant) is int for v in vals) else NOT_CONST
            return self.val(COLOR, "builtin", *(v.node for v in vals), data="rgb", constant=const)
        if name == "contrast_ratio":
            if len(raw_args) != 2:
                raise BError("E_ARITY", f"contrast_ratio expects 2 arguments, got {len(raw_args)}")
            fg, bg = self.infer(raw_args[0], symbols), self.infer(raw_args[1], symbols)
            self._check_type(fg, COLOR, "argument 1 to contrast_ratio")
            self._check_type(bg, COLOR, "argument 2 to contrast_ratio")
            const = (wcag_contrast_ratio(fg.constant[:3], bg.constant[:3])
                     if isinstance(fg.constant, tuple) and isinstance(bg.constant, tuple) else NOT_CONST)
            return self.val(FLOAT, "builtin", fg.node, bg.node, data="contrast_ratio", constant=const)
        if name in ("money_add", "money_sub", "money_mul"):
            if len(raw_args) != 2:
                raise BError("E_ARITY", f"{name} expects 2 arguments, got {len(raw_args)}")
            va, vb = self.infer(raw_args[0], symbols), self.infer(raw_args[1], symbols)
            if not (is_numeric(va.type) and is_numeric(vb.type)):
                raise BError("E_TYPE", f"{name} expects numeric arguments, got {va.type}, {vb.type}")
            return self.val(FLOAT, "builtin", va.node, vb.node, data=name)
        if name == "clamp":
            if len(raw_args) != 3:
                raise BError("E_ARITY", f"clamp expects 3 arguments (x, lo, hi), got {len(raw_args)}")
            vx, vlo, vhi = (self.infer(a, symbols) for a in raw_args)
            if not (is_numeric(vx.type) and is_numeric(vlo.type) and is_numeric(vhi.type)):
                raise BError("E_TYPE", f"clamp expects numeric arguments, got {vx.type}, {vlo.type}, {vhi.type}")
            out_t = self._common_type(self._common_type(vx.type, vlo.type), vhi.type)
            return self.val(out_t, "builtin", vx.node, vlo.node, vhi.node, data="clamp")
        str_sigs: dict[str, tuple[tuple[Type, ...], Type, str]] = {
            "str_contains": ((TEXT, TEXT), BOOL, "str_contains"),
            "contains": ((TEXT, TEXT), BOOL, "str_contains"),
            "str_starts": ((TEXT, TEXT), BOOL, "str_starts"),
            "starts_with": ((TEXT, TEXT), BOOL, "str_starts"),
            "str_ends": ((TEXT, TEXT), BOOL, "str_ends"),
            "ends_with": ((TEXT, TEXT), BOOL, "str_ends"),
            "str_lower": ((TEXT,), TEXT, "str_lower"),
            "str_upper": ((TEXT,), TEXT, "str_upper"),
            "str_trim": ((TEXT,), TEXT, "str_trim"),
            "str_split": ((TEXT, TEXT), Type("List", (TEXT,)), "str_split"),
            "split": ((TEXT, TEXT), Type("List", (TEXT,)), "str_split"),
            "str_join": ((Type("List", (TEXT,)), TEXT), TEXT, "str_join"),
            "str_replace": ((TEXT, TEXT, TEXT), TEXT, "str_replace"),
            "replace": ((TEXT, TEXT, TEXT), TEXT, "str_replace"),
        }
        if name in str_sigs:
            params, res, canonical_op = str_sigs[name]
            if len(raw_args) != len(params):
                raise BError("E_ARITY", f"{name} expects {len(params)} arguments, got {len(raw_args)}")
            vals = [self.infer(arg, symbols) for arg in raw_args]
            for idx, (v, expected) in enumerate(zip(vals, params), start=1):
                self._check_type(v, expected, f"argument {idx} to {name}")
            return self.val(res, "builtin", *(v.node for v in vals), data=canonical_op)
        return None

    def infer(self, ex: Expr, scope: dict[str, Symbol] | None = None,
              expected_type: Type | None = None) -> Value:
        symbols = self.symbols if scope is None else scope
        kind, p = ex.kind, ex.parts
        if kind == "let_expr":
            name, annotation, value_expr, body_expr = p
            if name.startswith("_b_"):
                raise BError("E_NAME", "Names starting _b_ are reserved for the B runtime")
            wanted = self._parse_type(annotation) if annotation is not None else None
            val = self.infer(value_expr, symbols, expected_type=wanted)
            typ = wanted if wanted is not None else val.type
            if typ == NONE:
                raise BError("E_TYPE", "A variable cannot be annotated None")
            self._check_type(val, typ, f"local binding {name}")
            node = self.guard(val.node, typ) if annotation is not None else val.node
            local = {**symbols, name: Symbol(typ, constant=self._at_runtime_constant(val.constant, typ),
                                             known_fields=val.known_fields)}
            body = self.infer(body_expr, local, expected_type=expected_type)
            res = self.val(body.type, "let_expr", node, body.node, data=name, constant=body.constant)
            res.known_fields = body.known_fields
            return res
        if kind == "record_lit":
            seen: set[str] = set()
            fields_t: list[tuple[str, Type]] = []
            nodes: list[ExprIR] = []
            for fname, fexpr in p:
                if fname in seen:
                    raise BError("E_NAME", f"Duplicate field {fname} in record literal")
                seen.add(fname)
                fv = self.infer(fexpr, symbols)
                fields_t.append((fname, fv.type))
                nodes.append(fv.node)
            return self.val(struct_record(fields_t), "record_make", *nodes,
                            data={"record": "<anonymous>", "fields": tuple(n for n, _ in fields_t)})
        if kind == "list_comp":
            body_expr, binder, source_expr, guard_expr = p
            collection, elements = self._list_scope("list comprehension", source_expr, symbols, binder)
            operands = [collection.node]
            body = self.infer(body_expr, elements)
            operands.append(body.node)
            if guard_expr is not None:
                guard = self.infer(guard_expr, elements)
                self._check_type(guard, BOOL, "list comprehension filter")
                operands.append(guard.node)
            return self.val(Type("List", (body.type,)), "list_comp", *operands, data=binder)
        if kind == "unit_tag":
            raw_expr, raw_dim = p
            dim = dim_of(self.type_aliases[raw_dim]) if raw_dim in self.type_aliases else raw_dim
            if dim not in self._all_dims():
                raise BError("E_UNIT", f"Unknown unit or currency {raw_dim}")
            v = self.infer(raw_expr, symbols)
            if is_dim_numeric(v.type):
                existing = dim_of(v.type)
                code = "E_CURRENCY" if (dim in self.currencies or existing in self.currencies) else "E_UNIT"
                raise BError(code, f"Cannot re-tag {v.type} as {dim}; use 'to' for unit conversion or scalar()")
            if v.type not in (INT, FLOAT):
                raise BError("E_TYPE", f"as {dim} requires Int or Float, got {v.type}")
            return self.val(with_dim(v.type, dim), v.node.op, *v.node.operands,
                            constant=v.constant, data=v.node.data, foreign=v.node.foreign_path)
        if kind == "unit_convert":
            raw_expr, raw_target = p
            target = dim_of(self.type_aliases[raw_target]) if raw_target in self.type_aliases else raw_target
            v = self.infer(raw_expr, symbols)
            src = dim_of(v.type)
            if src is None:
                raise BError("E_UNIT", f"Cannot convert dimensionless {v.type} to {raw_target}")
            if src in self.currencies or target in self.currencies:
                raise BError("E_CURRENCY", f"Cannot implicitly convert currency {src} to {target}; use an explicit exchange rate")
            if src not in self.units or target not in self.units:
                raise BError("E_UNIT", f"Unknown unit in conversion {src} to {raw_target}")
            src_base, src_scale = self.units[src]
            dst_base, dst_scale = self.units[target]
            if src_base != dst_base:
                raise BError("E_UNIT", f"Incompatible unit dimensions: cannot convert {src} ({src_base}) to {target} ({dst_base})")
            factor = src_scale / dst_scale
            res_type = with_dim(FLOAT, target)
            if factor == 1.0:
                const = float(v.constant) if isinstance(v.constant, (int, float)) and type(v.constant) is not bool else NOT_CONST
                return Value(res_type, self.guard(v.node, res_type), const)
            factor_node = ExprIR("literal", FLOAT, data=factor)
            const = self._const_op(operator.mul, float(v.constant) if isinstance(v.constant, (int, float)) and type(v.constant) is not bool else NOT_CONST, factor)
            return self.val(res_type, "mul", v.node, factor_node, constant=const)
        if kind == "record_with":
            base_expr, raw_updates = p
            bv = self.infer(base_expr, symbols)
            rec = self.records.get(bv.type.name)
            if rec is not None:
                rec_label = rec.name
                field_map = dict(rec.fields)
            elif is_struct_record(bv.type):
                rec_label = str(bv.type)
                field_map = dict(struct_fields(bv.type))
            else:
                raise BError("E_TYPE", f"with update requires a record value, got {bv.type}")
            seen: set[str] = set()
            operands = [bv.node]
            field_names: list[str] = []
            for fname, fexpr in raw_updates:
                if fname not in field_map:
                    raise BError("E_NAME", f"Record {rec_label} has no field {fname}")
                if fname in seen:
                    raise BError("E_NAME", f"Duplicate field {fname} in with update")
                seen.add(fname)
                fv = self.infer(fexpr, symbols, expected_type=field_map[fname])
                self._check_type(fv, field_map[fname], f"field {fname} of {rec_label}")
                fv = self._widen(fv, field_map[fname])
                operands.append(fv.node)
                field_names.append(fname)
            return self.val(bv.type, "record_with", *operands, data=tuple(field_names))
        if kind == "history_count":
            mode, past, current, source, raw_predicate = p
            collection, elements = self._list_scope(f"count {mode}", source, symbols, past, current)
            predicate = self.infer(raw_predicate, elements)
            if predicate.type != BOOL:
                raise BError("E_TYPE", f"count {mode} predicate needs Bool, got {predicate.type}")
            plan = history_plan(predicate.node, past, current, mode)
            return self.val(INT, "history_count", collection.node, predicate.node,
                            data={"mode": mode, "past": past, "current": current, **plan})
        if kind == "summarize":
            return self._summarize(ex, symbols)
        if kind == "each":
            return self._each(ex, symbols, expected_type=expected_type)
        if kind == "locals":
            bindings, result = p
            scope = dict(symbols)
            nodes = []
            for name, annotation, raw in bindings:
                if name in scope and scope[name].type.name == "Function" or name.startswith("_b_"):
                    raise BError("E_NAME", f"let {name} would hide a function or runtime name")
                value = self.infer(raw, scope)
                if annotation is not None:
                    wanted = self._parse_type(annotation)
                    self._check_type(value, wanted, f"let {name}")
                    value = self._widen(value, wanted)
                    typ = wanted
                else:
                    typ = value.type
                scope = {**scope, name: Symbol(typ)}
                nodes.append((name, typ, value.node))
            body = self.infer(result, scope)
            node = body.node
            for name, typ, value_node in reversed(nodes):
                node = ExprIR("bind", body.type, (value_node, node), data=name)
            return Value(body.type, node, NOT_CONST)
        if kind == "contains":
            item, container = self.infer(p[0], symbols), self.infer(p[1], symbols)
            kind_ = container.type.name
            if kind_ == "List":
                element = container.type.args[0]
            elif kind_ == "Dict" or container.type == TEXT:
                element = TEXT
            else:
                raise BError("E_TYPE", f"in needs a List, Dict, Text or a group, got {container.type}")
            if not (assignable(item.type, element) or assignable(element, item.type)):
                raise BError("E_TYPE", f"Cannot look for {item.type} in {container.type}")
            return self.val(BOOL, "contains", item.node, container.node)
        if kind == "lookup" and self.infer(p[0], symbols).type.name == "List":
            sequence, index = self.infer(p[0], symbols), self.infer(p[1], symbols)
            self._check_type(index, INT, "list index")
            return self.val(option(sequence.type.args[0]), "index", sequence.node, index.node)
        if kind == "lookup":
            dictionary = self.infer(p[0], symbols)
            key = self.infer(p[1], symbols)
            self._check_type(key, TEXT, "dictionary lookup key")
            if dictionary.type.name == "Dict":
                return self.val(option(dictionary.type.args[1]), "lookup", dictionary.node, key.node)
            if is_struct_record(dictionary.type):
                fmap = dict(struct_fields(dictionary.type))
                if type(key.constant) is str and key.constant in fmap:
                    return self.val(option(fmap[key.constant]), "lookup", dictionary.node, key.node)
                vt = list(fmap.values())[0]
                for ft in list(fmap.values())[1:]:
                    vt = self._common_type(vt, ft)
                return self.val(option(vt), "lookup", dictionary.node, key.node)
            raise BError("E_TYPE", f"Key lookup needs a Dict[Text, T], got {dictionary.type}")
        if kind == "coalesce":
            left = self.infer(p[0], symbols)
            if left.type.name != "Option":
                # A value that is never none needs no fallback. The fallback must still fit,
                # so a mistaken fallback of another type is caught.
                right = self.infer(p[1], symbols)
                empty = p[1].kind in ("list", "dict") and not p[1].parts
                if not empty and self._common_type(left.type, right.type) == ANY and ANY not in (left.type, right.type):
                    raise BError("E_TYPE", f"?? fallback {right.type} does not fit {left.type}")
                return left
            right = self.infer(p[1], symbols)
            inner = left.type.args[0]
            empty = p[1].kind in ("list", "dict") and not p[1].parts
            if empty and inner.name == ("List" if p[1].kind == "list" else "Dict"):
                # An empty [] or {} takes its element type from the other side of ??.
                right = Value(inner, ExprIR(p[1].kind, inner), NOT_CONST)
            if right.type == NONE:
                typ = left.type
            elif right.type.name == "Option":
                merged = self._common_type(inner, right.type.args[0])
                if merged == ANY and inner != ANY and right.type.args[0] != ANY:
                    raise BError(self._mismatch_code(inner, right.type.args[0]),
                                 f"Incompatible coalesce values: {inner} and {right.type}")
                typ = Type("Option", (merged,))
            elif right.type == ANY and inner != ANY:
                self._check_type(right, inner, "?? fallback")
                typ = inner
            else:
                typ = self._common_type(inner, right.type)
                if typ == ANY and inner != ANY and right.type != ANY:
                    raise BError(self._mismatch_code(inner, right.type),
                                 f"Incompatible coalesce values: {inner} and {right.type}")
            left = self._widen(left, option(typ))
            right = self._widen(right, typ)
            const = right.constant if left.constant is None else left.constant
            if left.constant is NOT_CONST:
                const = NOT_CONST
            return self.val(typ, "coalesce", left.node, right.node, constant=const)
        if kind == "conditional":
            cv = self.infer(p[0], symbols)
            self._check_type(cv, BOOL, "if condition")
            yv = self.infer(p[1], _narrowed(p[0], symbols, True), expected_type=expected_type)
            nv = self.infer(p[2], _narrowed(p[0], symbols, False), expected_type=expected_type)
            # Only literal empty branches lack competing element evidence.
            if not p[1].parts and (p[1].kind, nv.type.name) in (("list", "List"), ("dict", "Dict")):
                yv = Value(nv.type, ExprIR(p[1].kind, nv.type), NOT_CONST)
            elif not p[2].parts and (p[2].kind, yv.type.name) in (("list", "List"), ("dict", "Dict")):
                nv = Value(yv.type, ExprIR(p[2].kind, yv.type), NOT_CONST)
            typ = self._common_type(yv.type, nv.type)
            if typ == ANY and yv.type != ANY and nv.type != ANY:
                raise BError(self._mismatch_code(yv.type, nv.type),
                             f"if branches have incompatible types: {yv.type} versus {nv.type}")
            if needs_dynamic_guard(yv.type, typ):
                self._check_type(yv, typ, "if then branch")
            if needs_dynamic_guard(nv.type, typ):
                self._check_type(nv, typ, "if else branch")
            yv = self._widen(yv, typ)
            nv = self._widen(nv, typ)
            const = NOT_CONST
            if type(cv.constant) is bool:
                const = yv.constant if cv.constant else nv.constant
            return self.val(typ, "conditional", cv.node, yv.node, nv.node, constant=const)
        if kind == "literal":
            raw = p[0]
            typ = BOOL if type(raw) is bool else INT if type(raw) is int else FLOAT if type(raw) is float else TEXT if type(raw) is str else NONE
            return self.val(typ, "literal", data=raw, constant=raw)
        if kind == "match":
            scrut_expr, raw_arms = p
            sv = self.infer(scrut_expr, symbols)
            edef = self.enums.get(sv.type.name)
            if edef is None:
                raise BError("E_MATCH", f"match requires an enum value, got {sv.type}")
            vmap = {v.name: v for v in edef.variants}
            seen_variants: set[str] = set()
            has_wildcard = False
            arm_vals: list[Value] = []
            arm_meta: list[tuple[str | None, tuple[str, ...]]] = []
            for (pat_path, binders), arm_expr in raw_arms:
                if has_wildcard:
                    raise BError("E_MATCH", "Unreachable match arm after wildcard '_'")
                if pat_path == "_":
                    if binders:
                        raise BError("E_MATCH", "Wildcard '_' cannot bind variables")
                    has_wildcard = True
                    av = self.infer(arm_expr, symbols, expected_type=expected_type)
                    arm_vals.append(av)
                    arm_meta.append((None, ()))
                    continue
                if "." not in pat_path:
                    raise BError("E_MATCH", f"Match pattern {pat_path!r} must be EnumName.Variant or '_'")
                enum_part, var_name = pat_path.rsplit(".", 1)
                resolved_enum = self.type_aliases[enum_part].name if enum_part in self.type_aliases else enum_part
                if resolved_enum != edef.name:
                    raise BError("E_MATCH", f"Pattern {pat_path} does not match enum {edef.name}")
                if var_name not in vmap:
                    raise BError("E_MATCH", f"Enum {edef.name} has no variant {var_name}")
                if var_name in seen_variants:
                    raise BError("E_MATCH", f"Duplicate match arm for {edef.name}.{var_name}")
                seen_variants.add(var_name)
                vdef = vmap[var_name]
                if len(binders) != len(vdef.fields):
                    raise BError("E_ARITY", f"{edef.name}.{var_name} expects {len(vdef.fields)} binder(s), got {len(binders)}")
                if len(set(binders)) != len(binders):
                    raise BError("E_NAME", f"Duplicate binder in match arm {pat_path}")
                local = symbols.copy()
                for bname, (_, ftype) in zip(binders, vdef.fields):
                    if bname.startswith("_b_") or bname in {"true", "false", "none", "if", "not"}:
                        raise BError("E_NAME", f"Reserved match binder {bname}")
                    if bname != "_":
                        local[bname] = Symbol(ftype)
                av = self.infer(arm_expr, local, expected_type=expected_type)
                arm_vals.append(av)
                arm_meta.append((var_name, tuple(binders)))
            if not has_wildcard:
                missing = [v.name for v in edef.variants if v.name not in seen_variants]
                if missing:
                    raise BError("E_EXHAUSTIVE", f"Non-exhaustive match on {edef.name}: missing {', '.join(missing)}")
            res_type = arm_vals[0].type
            for av in arm_vals[1:]:
                merged = self._common_type(res_type, av.type)
                if merged == ANY and res_type != ANY and av.type != ANY:
                    raise BError(self._mismatch_code(res_type, av.type),
                                 f"match arms have incompatible types: {res_type} versus {av.type}")
                res_type = merged
            arm_nodes = [self._widen(av, res_type).node for av in arm_vals]
            return self.val(res_type, "match", sv.node, *arm_nodes,
                            data={"enum": edef.name, "arms": tuple(arm_meta)})
        if kind == "name":
            name = p[0]
            if name not in symbols:
                raise BError("E_NAME", f"Unknown name {name}")
            sym = symbols[name]
            emit_name = sym.internal_name or name
            if sym.action_params is not None:
                return self.val(action_type(sym.action_params), "action_ref", data=emit_name)
            res = self.val(sym.type, "name", data=emit_name, constant=sym.constant)
            res.known_fields = sym.known_fields
            return res
        if kind == "list":
            elem_expected = expected_type.args[0] if (expected_type is not None and expected_type.name == "List") else None
            items = [self.infer(i, symbols, expected_type=elem_expected) for i in p]
            element_type = ANY
            if items:
                element_type = items[0].type
                for i in items[1:]:
                    merged = self._common_type(element_type, i.type)
                    if merged == ANY and element_type != ANY and i.type != ANY:
                        raise BError(self._mismatch_code(element_type, i.type),
                                     f"List contains incompatible element types: {element_type} versus {i.type}")
                    element_type = merged
            items = [self._widen(item, element_type) for item in items]
            const = [i.constant for i in items] if all(i.constant is not NOT_CONST for i in items) else NOT_CONST
            return self.val(Type("List", (element_type,)), "list", *(v.node for v in items), constant=const)
        if kind == "dict":
            pairs: list[tuple[Value, Value]] = []
            value_type = None
            for key_expr, value_expr in p:
                key, val = self.infer(key_expr, symbols), self.infer(value_expr, symbols)
                self._check_type(key, TEXT, "dictionary key")
                pairs.append((key, val))
                if value_type is None:
                    value_type = val.type
                else:
                    merged = self._common_type(value_type, val.type)
                    if merged == ANY and value_type != ANY and val.type != ANY:
                        raise BError(self._mismatch_code(value_type, val.type),
                                     f"Dictionary values disagree: {value_type} versus {val.type}")
                    value_type = merged
            value_type = value_type or ANY
            flattened = [node for key, val in pairs
                         for node in (key.node, self._widen(val, value_type).node)]
            return self.val(Type("Dict", (TEXT, value_type)), "dict", *flattened)
        if kind == "named_record":
            name, literal = p
            name, inner = p
            if name not in self.records:
                raise BError("E_TYPE", f"Unknown record {name}")
            value = self.infer(inner, symbols)
            wanted = Type(name)
            self._check_type(value, wanted, f"{name} {{...}}")
            return Value(wanted, self.guard(value.node, wanted))
        if kind == "record":
            fields = [(name, self.infer(value, symbols)) for name, value in p]
            typ = record_type([(name, value.type) for name, value in fields])
            return self.val(typ, "record", *(value.node for _, value in sorted(fields, key=lambda f: f[0])),
                            data=tuple(sorted(name for name, _ in fields)))
        if kind == "attr":
            base, name = p
            bv = self.infer(base, symbols)
            if bv.type == MODULE and base.kind == "name" and base.parts[0] in symbols:
                mod_exports = symbols[base.parts[0]].b_module
                if mod_exports is not None:
                    if name not in mod_exports:
                        raise BError("E_NAME", f"Module {base.parts[0]} has no export {name}")
                    msym = mod_exports[name]
                    emit_name = msym.internal_name or name
                    if msym.action_params is not None:
                        return self.val(action_type(msym.action_params), "action_ref", data=emit_name)
                    if msym.enum_name is not None:
                        return self.val(Type("Enum"), "name", data=msym.enum_name)
                    res = self.val(msym.type, "name", data=emit_name, constant=msym.constant)
                    res.known_fields = msym.known_fields
                    return res
            if bv.type == Type("Enum"):
                ename = bv.node.data
                if base.kind == "name" and base.parts[0] in symbols and symbols[base.parts[0]].enum_name:
                    ename = symbols[base.parts[0]].enum_name
                edef = self.enums.get(ename)
                if edef is None:
                    raise BError("E_NAME", f"Unknown enum {ename}")
                vdef = next((v for v in edef.variants if v.name == name), None)
                if vdef is None:
                    raise BError("E_NAME", f"Enum {edef.name} has no variant {name}")
                if not vdef.fields:
                    return self.val(Type(edef.name), "enum_make",
                                    data={"enum": edef.name, "variant": name})
                return self.val(Type("Function"), "enum_ctor",
                                data={"enum": edef.name, "variant": name})
            if bv.type.name in self.records:
                rec = self.records[bv.type.name]
                for fname, ftype in rec.fields:
                    if fname == name:
                        return self.val(ftype, "record_field", bv.node, data=name)
                raise BError("E_TYPE", f"No field {name} in {rec.name}")
            if is_struct_record(bv.type):
                for fname, ftype in struct_fields(bv.type):
                    if fname == name:
                        return self.val(ftype, "record_field", bv.node, data=name)
                raise BError("E_NAME", f"Record {bv.type} has no field {name}")
            if bv.known_fields is not None:
                if name in bv.known_fields:
                    return self.val(bv.known_fields[name], "record_field", bv.node, data=name)
                raise BError("E_NAME", f"Summary has no field {name}")
            if bv.type.name == "Opaque":
                raise BError("E_TYPE", f"Call a declared method of {bv.type.args[0].name}; "
                             f"B does not read its attribute {name} directly")
            if bv.type not in (MODULE, ANY):
                raise BError("E_TYPE", f"Cannot access attribute {name} on {bv.type}")
            path = self._foreign_path(ex, symbols)
            if path in ATTRIBUTES:
                ref = self.val(ATTRIBUTES[path], "attr", bv.node, data=name, foreign=path)
                ref.node = self.guard(ref.node, ATTRIBUTES[path])
                return ref
            if path and self.registry.lookup(path):
                if path.startswith("js:"):
                    self.used_foreign.add(path)
                return self.val(Type("Function"), "attr", bv.node, data=name, foreign=path)
            if path and path.startswith("js:"):
                raise BError("E_FOREIGN", f"Unregistered Node export {path}; declare its foreign signature")
            declared_below = path and any(key.startswith(path + ".") for key in self.registry.symbols)
            if path and path.startswith(("go:", "rust:", "cs:")) and not declared_below:
                raise BError("E_FOREIGN", f"{path} is not a function B can type: it is missing, overloaded, generic, "
                             "variadic, or uses types B does not map (structs, pointers, channels)")
            if path and path.startswith("net:"):
                raise BError("E_FOREIGN", f"Unregistered .NET symbol {path}")
            if path and path.startswith("rs:"):
                raise BError("E_FOREIGN", f"Unregistered Rust symbol {path}")
            if path and path.startswith("py:") and not declared_below:
                self.warn("W_UNCHECKED_FOREIGN", f"Unspecified Python symbol {path}; no static signature available")
            return self.val(ANY, "attr", bv.node, data=name, foreign=path)
        if USE_NEW_WORDS and kind == "invoke" and p[0].kind == "name" and p[0].parts[0] not in symbols:
            from .source_words import aliases, original_words
            name, raw = p[0].parts[0], p[1]
            if name in aliases():
                if any(not isinstance(arg, Expr) for arg in raw):
                    raise BError("E_TYPE", "Named arguments are only supported for record constructors")
                canonical = aliases()[name]
                if canonical in CORE_WORDS:
                    return self._core_word(canonical, [self.infer(arg, symbols) for arg in raw])
                return self._infer_builtin(canonical, raw, symbols, expected_type, canonical=True)
            is_view_text = name == "text" and (expected_type == VIEW or any(not isinstance(arg, Expr) for arg in raw))
            if name in original_words() and not is_view_text:
                raise BError("E_NAME", f"{name} was renamed to {original_words()[name]} in B 0.38")
        if kind == "invoke" and p[0].kind == "name" and p[0].parts[0] in CORE_WORDS \
                and p[0].parts[0] not in symbols:
            is_ui_text = (p[0].parts[0] == "text" and (
                expected_type == VIEW or any(not isinstance(arg, Expr) for arg in p[1])
            ))
            if not is_ui_text:
                if any(not isinstance(arg, Expr) for arg in p[1]):
                    raise BError("E_TYPE", "Named arguments are only supported for record constructors")
                return self._core_word(p[0].parts[0], [self.infer(a, symbols) for a in p[1]])
        if kind == "invoke" and p[0].kind == "attr":
            owner = self.infer(p[0].parts[0], symbols)
            if owner.type.name == "Opaque":
                typename, method = owner.type.args[0].name, p[0].parts[1]
                sig = self.methods.get((typename, method))
                if sig is None:
                    raise BError("E_FOREIGN", f"{typename} has no declared method {method}; "
                                 f"declare it with foreign {typename}.{method}(...) -> T")
                values = [self.infer(a, symbols) for a in p[1]]
                if len(values) != len(sig.params):
                    raise BError("E_ARITY", f"{typename}.{method} expects {len(sig.params)} arguments, got {len(values)}")
                for i, (v, t) in enumerate(zip(values, sig.params), 1):
                    self._check_type(v, t, f"argument {i} to {typename}.{method}")
                attr = ExprIR("attr", Type("Function"), (owner.node,), data=method)
                call = self.val(sig.result, "call", attr, *(self.guard(v.node, t) for v, t in zip(values, sig.params)),
                                foreign=f"method:{typename}.{method}")
                call.node = self.guard(call.node, sig.result)
                return call
        if kind == "invoke":
            target, raw_args = p
            has_named = any(isinstance(a, tuple) and len(a) == 3 and a[0] == "named" for a in raw_args)
            if target.kind == "name" and target.parts[0] not in symbols:
                ui_val = check_ui_call(self, target.parts[0], raw_args, symbols)
                if ui_val is not None:
                    return ui_val
            if not has_named and target.kind == "name":
                builtin_val = self._infer_builtin(target.parts[0], raw_args, symbols, expected_type=expected_type)
                if builtin_val is not None:
                    return builtin_val
            tv = self.infer(target, symbols)
            if tv.node.op == "enum_ctor":
                if has_named:
                    raise BError("E_TYPE", "Enum variant constructors use positional arguments")
                ename = tv.node.data["enum"]
                vname = tv.node.data["variant"]
                vdef = next(v for v in self.enums[ename].variants if v.name == vname)
                values = [self.infer(arg, symbols) for arg in raw_args]
                if len(values) != len(vdef.fields):
                    raise BError("E_ARITY", f"{ename}.{vname} expects {len(vdef.fields)} argument(s), got {len(values)}")
                checked_nodes = []
                for idx, ((_, ftype), val) in enumerate(zip(vdef.fields, values), start=1):
                    self._check_type(val, ftype, f"argument {idx} to {ename}.{vname}")
                    checked_nodes.append(self._widen(val, ftype).node)
                return self.val(Type(ename), "enum_make", *checked_nodes,
                                data={"enum": ename, "variant": vname})
            if tv.node.op == "action_ref":
                if has_named:
                    raise BError("E_EVENT", "Action bindings use positional arguments")
                aname = tv.node.data
                expected_params = tv.type.args
                values = [self.infer(arg, symbols) for arg in raw_args]
                if len(values) != len(expected_params):
                    raise BError("E_ARITY", f"Action {aname} expects {len(expected_params)} argument(s), got {len(values)}")
                checked_nodes = []
                for idx, (val, exp_t) in enumerate(zip(values, expected_params), start=1):
                    self._check_type(val, exp_t, f"argument {idx} to action {aname}")
                    checked_nodes.append(self._widen(val, exp_t).node)
                return self.val(ACTION, "action_bind", *checked_nodes, data=aname)
            # Record constructor call (local or imported B module)
            rec: RecordDef | None = None
            if target.kind == "name" and target.parts[0] in self.records and symbols[target.parts[0]].is_record:
                rec = self.records[target.parts[0]]
            elif tv.node.op == "name" and tv.node.data in self.records:
                rec = self.records[tv.node.data]
            if rec is not None:
                if has_named:
                    field_map = dict(rec.fields)
                    provided: dict[str, Value] = {}
                    for arg in raw_args:
                        if isinstance(arg, tuple) and len(arg) == 3 and arg[0] == "named":
                            _, fname, fexpr = arg
                        elif isinstance(arg, Expr) and arg.kind == "name":
                            fname, fexpr = arg.parts[0], arg
                        else:
                            raise BError("E_TYPE", f"Named record construction for {rec.name} expects field: expr or shorthand field names")
                        if fname not in field_map:
                            raise BError("E_NAME", f"Record {rec.name} has no field {fname}")
                        if fname in provided:
                            raise BError("E_NAME", f"Duplicate field {fname} in {rec.name}")
                        provided[fname] = self.infer(fexpr, symbols, expected_type=field_map[fname])
                    missing = [fname for fname, _ in rec.fields if fname not in provided]
                    if missing:
                        raise BError("E_ARITY", f"Record {rec.name} missing field(s): {', '.join(missing)}")
                    checked_nodes = []
                    for fname, ftype in rec.fields:
                        val = provided[fname]
                        self._check_type(val, ftype, f"field {fname} of {rec.name}")
                        checked_nodes.append(self._widen(val, ftype).node)
                    return self.val(Type(rec.name), "record_make", *checked_nodes,
                                    data={"record": rec.name, "fields": tuple(n for n, _ in rec.fields)})
                values = [self.infer(arg, symbols) for arg in raw_args]
                if len(values) != len(rec.fields):
                    raise BError("E_ARITY", f"Record {rec.name} expects {len(rec.fields)} fields, got {len(values)}")
                checked_nodes = []
                for (fname, ftype), val in zip(rec.fields, values):
                    self._check_type(val, ftype, f"field {fname} of {rec.name}")
                    checked_nodes.append(self._widen(val, ftype).node)
                return self.val(Type(rec.name), "record_make", *checked_nodes,
                                data={"record": rec.name, "fields": tuple(n for n, _ in rec.fields)})
            if has_named:
                raise BError("E_TYPE", "Named arguments are only supported for record constructors and UI elements")
            values = [self.infer(arg, symbols) for arg in raw_args]
            path = self._foreign_path(target, symbols)
            ref = self.registry.lookup(path)
            binding = ref.binding if ref else None
            if binding is None and target.kind == "name":
                binding = symbols[target.parts[0]].signature
            elif binding is None and target.kind == "attr" and target.parts[0].kind == "name":
                mod_sym = symbols.get(target.parts[0].parts[0])
                if mod_sym and mod_sym.b_module and target.parts[1] in mod_sym.b_module:
                    binding = mod_sym.b_module[target.parts[1]].signature
            if binding:
                label = path or (target.parts[0] if target.kind == "name" else f"{target.parts[0].parts[0]}.{target.parts[1]}")
                sig = self._resolve_binding(binding, values, label)
                if not sig.required <= len(values) <= len(sig.params):
                    wanted = str(sig.required) if sig.required == len(sig.params) else f"{sig.required}–{len(sig.params)}"
                    raise BError("E_ARITY", f"{label} expects {wanted} arguments, got {len(values)}")
                for idx, (v, expected) in enumerate(zip(values, sig.params), start=1):
                    self._check_type(v, expected, f"argument {idx} to {label}")
                    # Static false-friend check: JavaScript Number 53-bit precision boundary.
                    if path and path.startswith("js:") and type(v.constant) is int and abs(v.constant) > JS_MAX_SAFE_INT:
                        raise BError("E_FALSE_FRIEND",
                                     f"Integer literal {v.constant} passed to {label} exceeds JavaScript safe integer range (2^53 - 1)")
                precondition_proved = False
                if not path and target.kind == "name":
                    native = symbols[target.parts[0]]
                    if native.requires is not None:
                        constants = {
                            name: self._at_runtime_constant(value.constant, expected)
                            for name, value, expected in zip(native.parameter_names, values, sig.params)
                        }
                        known = contract_constant(native.requires, {
                            name: value for name, value in constants.items() if value is not NOT_CONST
                        })
                        if known is False:
                            raise BError("E_PRECONDITION", f"Call to {label} violates its requires clause")
                        precondition_proved = known is True
                children = [tv.node] + [self.guard(v.node, t) if path else v.node
                                       for v, t in zip(values, sig.params)]
                if ref is not None:
                    self.used_foreign.add(ref.path)
                    if ref.provenance not in ("curated-builtin", "verified-host-snapshot",
                                              "verified-go-host-snapshot", "verified-rs-host-snapshot",
                                              "user-declaration"):
                        assumed = f"{ref.path} ({ref.provenance}): signature assumed, not behavior proved"
                        if assumed not in self.assumptions:
                            self.assumptions.append(assumed)
                result = self.val(sig.result, "call", *children, foreign=path)
                if precondition_proved:
                    result.node = replace(result.node, precondition_proved=True)
                if path:
                    result.node = self.guard(result.node, sig.result)
                if path in self.catching:
                    caught = Type("Option", (sig.result,))
                    return self.val(caught, "catch", result.node, data=self.catching[path])
                return result
            if path and path.startswith(("net:", "go:", "rs:")):
                raise BError("E_FOREIGN", f"Unregistered foreign call {path}")
            if tv.type != ANY:
                raise BError("E_TYPE", f"Cannot call value of type {tv.type}")
            if not path or not path.startswith("py:"):
                self.warn("W_UNCHECKED_FOREIGN", f"Unspecified call {path or '<computed>'}; no static signature available")
            return self.val(ANY, "call", tv.node, *(v.node for v in values), foreign=path)
        if kind in OPS:
            lhs, rhs = self.infer(p[0], symbols), self.infer(p[1], symbols)
            ld, rd = dim_of(lhs.type), dim_of(rhs.type)
            if kind == "add" and lhs.type == rhs.type == TEXT:
                typ = TEXT
            elif kind == "add" and lhs.type.name == rhs.type.name == "List":
                typ = self._common_type(lhs.type, rhs.type)
                if typ.args[0] == ANY and lhs.type.args[0] != ANY and rhs.type.args[0] != ANY:
                    raise BError(self._mismatch_code(lhs.type.args[0], rhs.type.args[0]),
                                 f"Cannot concatenate lists of {lhs.type.args[0]} and {rhs.type.args[0]}")
                lhs, rhs = self._widen(lhs, typ), self._widen(rhs, typ)
            elif ld is not None or rd is not None:
                if kind in ("add", "sub"):
                    if ld != rd:
                        raise BError(self._mismatch_code(lhs.type, rhs.type),
                                     f"Cannot {kind} incompatible dimensioned types {lhs.type} and {rhs.type}")
                    typ = self._common_type(lhs.type, rhs.type)
                elif kind == "mul":
                    if ld is not None and rd is not None:
                        raise BError(self._mismatch_code(lhs.type, rhs.type),
                                     f"Cannot multiply dimensioned values {lhs.type} and {rhs.type} directly; use scalar()")
                    if ld is not None and rhs.type in NUMERIC:
                        base = FLOAT if (is_dim_float(lhs.type) or rhs.type == FLOAT) else INT
                        typ = with_dim(base, ld)
                    elif rd is not None and lhs.type in NUMERIC:
                        base = FLOAT if (is_dim_float(rhs.type) or lhs.type == FLOAT) else INT
                        typ = with_dim(base, rd)
                    else:
                        raise BError("E_TYPE", f"mul requires numbers, got {lhs.type} and {rhs.type}")
                elif kind == "div":
                    if ld is not None and rd is None and rhs.type in NUMERIC:
                        typ = with_dim(FLOAT, ld)
                    elif ld is not None and ld == rd:
                        typ = FLOAT
                    else:
                        raise BError(self._mismatch_code(lhs.type, rhs.type),
                                     f"Cannot divide {lhs.type} by {rhs.type}")
                elif kind == "mod":
                    if ld != rd or not (is_dim_int(lhs.type) and is_dim_int(rhs.type)):
                        raise BError(self._mismatch_code(lhs.type, rhs.type),
                                     f"Cannot take remainder of {lhs.type} and {rhs.type}")
                    typ = lhs.type
                else:
                    raise BError("E_TYPE", f"Unsupported dimensioned op {kind}")
            elif lhs.type in NUMERIC + (ANY,) and rhs.type in NUMERIC + (ANY,):
                typ = FLOAT if kind == "div" else self._common_type(lhs.type, rhs.type)
            else:
                raise BError("E_TYPE", f"{kind} requires numbers, got {lhs.type} and {rhs.type}")
            if kind in ("div", "mod") and rhs.constant == 0:
                raise BError("E_DIV_ZERO", "Division by zero is guaranteed")
            return self.val(typ, kind, lhs.node, rhs.node,
                            constant=self._const_op(OPS[kind], lhs.constant, rhs.constant))
        if kind == "cmp":
            lhs, op, rhs = p
            lv, rv = self.infer(lhs, symbols), self.infer(rhs, symbols)
            if op not in ("==", "!=") and not (supports_ordering(lv.type) and supports_ordering(rv.type)):
                raise BError("E_TYPE", f"Operator {op} cannot order {lv.type} and {rv.type}")
            if lv.type != ANY and rv.type != ANY and not (assignable(lv.type, rv.type) or assignable(rv.type, lv.type)):
                raise BError(self._mismatch_code(lv.type, rv.type), f"Cannot compare {lv.type} and {rv.type}")
            return self.val(BOOL, "cmp", lv.node, rv.node, data=op,
                            constant=self._const_op(CMP[op], lv.constant, rv.constant))
        if kind in ("and", "or"):
            left, right = self.infer(p[0], symbols), self.infer(p[1], symbols)
            self._check_type(left, BOOL, kind)
            self._check_type(right, BOOL, kind)
            fn = (lambda a, b: a and b) if kind == "and" else (lambda a, b: a or b)
            return self.val(BOOL, kind, left.node, right.node,
                            constant=self._const_op(fn, left.constant, right.constant))
        if kind in ("not", "neg"):
            operand = self.infer(p[0], symbols)
            if kind == "not":
                self._check_type(operand, BOOL, kind)
                return self.val(BOOL, kind, operand.node, constant=self._const_op(operator.not_, operand.constant))
            if is_dim_numeric(operand.type):
                return self.val(operand.type, kind, operand.node, constant=self._const_op(operator.neg, operand.constant))
            wanted = INT if operand.type == INT else FLOAT
            self._check_type(operand, wanted, kind)
            return self.val(operand.type, kind, operand.node,
                            constant=self._const_op(operator.neg, operand.constant))
        raise BError("E_INTERNAL", f"Unrecognized expression {kind}")

    def _contract(self, expr: Expr, scope: dict[str, Symbol], allowed: set[str], label: str) -> ExprIR:
        node = self.infer(expr, scope)
        self._check_type(node, BOOL, label)
        validate_predicate(node.node, allowed)
        return node.node

    def _pure_captures(self, node: ExprIR, locals_: set[str]) -> None:
        if node.op == "match":
            self._pure_captures(node.operands[0], locals_)
            for body, (_, binders) in zip(node.operands[1:], node.data["arms"]):
                self._pure_captures(body, locals_.union(b for b in binders if b != "_"))
            return
        if node.op == "let_expr":
            self._pure_captures(node.operands[0], locals_)
            self._pure_captures(node.operands[1], locals_ | {node.data})
            return
        if node.op == "list_comp":
            self._pure_captures(node.operands[0], locals_)
            bound = locals_ | {node.data}
            for child in node.operands[1:]:
                self._pure_captures(child, bound)
            return
        if node.op == "history_count":
            self._pure_captures(node.operands[0], locals_)
            self._pure_captures(node.operands[1], locals_ | {node.data["past"], node.data["current"]})
            return
        if node.op == "bind":
            self._pure_captures(node.operands[0], locals_)
            self._pure_captures(node.operands[1], locals_ | {node.data})
            return
        if node.op == "each":
            self._pure_captures(node.operands[0], locals_)
            for child in node.operands[1:]:
                self._pure_captures(child, locals_ | set(node.data["binders"]))
            return
        if node.op == "summarize":
            self._pure_captures(node.operands[0], locals_)
            bound = locals_ | {node.data["binder"]}
            for field_operand in node.operands[1:]:
                self._pure_captures(field_operand, bound)
            return
        if node.op == "name" and node.data not in locals_:
            sym = self.symbols.get(node.data)
            if not sym or (sym.type != Type("Function")
                           and (sym.constant is NOT_CONST or type(sym.constant) not in (int, float, bool, str))):
                raise BError("E_EFFECT", f"Pure function captures unproven global state: {node.data}")
        for operand in node.operands:
            self._pure_captures(operand, locals_)

    @staticmethod
    def _prefix_type(typ: Type, renamed_types: dict[str, str]) -> Type:
        new_name = renamed_types.get(typ.name, typ.name)
        new_args = tuple(Compiler._prefix_type(a, renamed_types) for a in typ.args)
        return Type(new_name, new_args)

    @staticmethod
    def _prefix_expr(node: ExprIR, renamed_vals: dict[str, str], renamed_types: dict[str, str],
                     locals_: set[str]) -> ExprIR:
        new_typ = Compiler._prefix_type(node.typ, renamed_types)
        if node.op == "name":
            if node.data not in locals_ and node.data in renamed_vals:
                return replace(node, typ=new_typ, data=renamed_vals[node.data])
            return replace(node, typ=new_typ)
        if node.op in ("let_expr", "list_comp", "bind"):
            v0 = Compiler._prefix_expr(node.operands[0], renamed_vals, renamed_types, locals_)
            bound = locals_ | {node.data}
            rest = tuple(Compiler._prefix_expr(c, renamed_vals, renamed_types, bound) for c in node.operands[1:])
            return replace(node, typ=new_typ, operands=(v0, *rest))
        if node.op == "each":
            v0 = Compiler._prefix_expr(node.operands[0], renamed_vals, renamed_types, locals_)
            bound = locals_ | set(node.data["binders"])
            rest = tuple(Compiler._prefix_expr(c, renamed_vals, renamed_types, bound) for c in node.operands[1:])
            return replace(node, typ=new_typ, operands=(v0, *rest))
        if node.op == "summarize":
            v0 = Compiler._prefix_expr(node.operands[0], renamed_vals, renamed_types, locals_)
            bound = locals_ | {node.data["binder"]}
            rest = tuple(Compiler._prefix_expr(c, renamed_vals, renamed_types, bound) for c in node.operands[1:])
            return replace(node, typ=new_typ, operands=(v0, *rest))
        if node.op == "history_count":
            v0 = Compiler._prefix_expr(node.operands[0], renamed_vals, renamed_types, locals_)
            bound = locals_ | {node.data["past"], node.data["current"]}
            v1 = Compiler._prefix_expr(node.operands[1], renamed_vals, renamed_types, bound)
            return replace(node, typ=new_typ, operands=(v0, v1))
        if node.op == "match":
            s0 = Compiler._prefix_expr(node.operands[0], renamed_vals, renamed_types, locals_)
            arms = []
            for arm_node, (_, binders) in zip(node.operands[1:], node.data["arms"]):
                arms.append(Compiler._prefix_expr(arm_node, renamed_vals, renamed_types, locals_ | set(binders)))
            new_data = {**node.data, "enum": renamed_types.get(node.data["enum"], node.data["enum"])}
            return replace(node, typ=new_typ, operands=(s0, *arms), data=new_data)
        if node.op == "enum_make":
            kids = tuple(Compiler._prefix_expr(c, renamed_vals, renamed_types, locals_) for c in node.operands)
            new_data = {**node.data, "enum": renamed_types.get(node.data["enum"], node.data["enum"])}
            return replace(node, typ=new_typ, operands=kids, data=new_data)
        if node.op == "record_make":
            kids = tuple(Compiler._prefix_expr(c, renamed_vals, renamed_types, locals_) for c in node.operands)
            new_data = {**node.data, "record": renamed_types.get(node.data["record"], node.data["record"])}
            return replace(node, typ=new_typ, operands=kids, data=new_data)
        kids = tuple(Compiler._prefix_expr(c, renamed_vals, renamed_types, locals_) for c in node.operands)
        return replace(node, typ=new_typ, operands=kids)

    def _import_b_module(self, raw_path: str, alias: str) -> StmtIR:
        base = self.base_dir or Path.cwd()
        candidate = base / raw_path
        if not candidate.suffix:
            candidate = candidate.with_suffix(".bee")
        resolved = candidate.resolve()
        if not resolved.exists():
            raise BError("E_IMPORT", f"B module not found: {raw_path} (searched {resolved})")
        if resolved in self.loading:
            raise BError("E_IMPORT_CYCLE", f"Circular B module import: {resolved}")
        sub_source = resolved.read_text(encoding="utf-8")
        sub = Compiler(base_dir=resolved.parent, loading=self.loading | {resolved})
        sub_compiled = sub.compile(sub_source)
        sub_ir = sub_compiled.ir
        prefix = f"__m_{alias}__"
        renamed_types: dict[str, str] = {}
        renamed_vals: dict[str, str] = {}
        for rname in sub.records:
            renamed_types[rname] = prefix + rname
            renamed_vals[rname] = prefix + rname
        for ename in sub.enums:
            renamed_types[ename] = prefix + ename
            renamed_vals[ename] = prefix + ename
        for sname in sub.styles:
            renamed_vals[sname] = prefix + sname
        for vname in sub.views:
            renamed_vals[vname] = prefix + vname
        for st in sub_ir.statements:
            if st.op in ("let", "fn") and st.name:
                renamed_vals[st.name] = prefix + st.name

        for uname, uinfo in sub.units.items():
            if uname not in self.units:
                self.units[uname] = uinfo
            self.type_aliases[f"{alias}.{uname}"] = with_dim(FLOAT, uname)
        for cname in sub.currencies:
            self.currencies.add(cname)
            self.type_aliases[f"{alias}.{cname}"] = with_dim(FLOAT, cname)

        exports: dict[str, Symbol] = {}
        for rname, rdef in sub.records.items():
            pname = renamed_types[rname]
            pfields = tuple((fn, self._prefix_type(ft, renamed_types)) for fn, ft in rdef.fields)
            self.records[pname] = RecordDef(pname, pfields)
            self.type_aliases[f"{alias}.{rname}"] = Type(pname)
            exports[rname] = Symbol(
                Type("Function"),
                signature=Signature(tuple(t for _, t in pfields), Type(pname)),
                effects=frozenset(), is_record=True, record_name=pname, internal_name=pname,
            )
        for ename, edef in sub.enums.items():
            pname = renamed_types[ename]
            pvars = tuple(
                EnumVariantDef(v.name, tuple((fn, self._prefix_type(ft, renamed_types)) for fn, ft in v.fields))
                for v in edef.variants
            )
            self.enums[pname] = EnumDef(pname, pvars)
            self.type_aliases[f"{alias}.{ename}"] = Type(pname)
            exports[ename] = Symbol(Type("Enum"), enum_name=pname, internal_name=pname)
        for sname, sdef in sub.styles.items():
            pname = renamed_vals[sname]
            self.styles[pname] = StyleDef(pname, renamed_vals.get(sdef.parent) if sdef.parent else None, sdef.props)
            self.style_meta[pname] = sub.style_meta.get(sname, {})
            exports[sname] = Symbol(STYLE, constant=self.style_meta[pname], internal_name=pname)
        for st in sub_ir.statements:
            if st.op == "let" and st.name:
                pname = renamed_vals[st.name]
                ptyp = self._prefix_type(st.typ, renamed_types)
                pexpr = self._prefix_expr(st.expr, renamed_vals, renamed_types, set())
                self.imported_stmts.append(replace(st, name=pname, typ=ptyp, expr=pexpr))
                orig_sym = sub.symbols[st.name]
                exports[st.name] = Symbol(ptyp, constant=orig_sym.constant, known_fields=orig_sym.known_fields, internal_name=pname)
            elif st.op == "fn" and st.name:
                pname = renamed_vals[st.name]
                ptyp = self._prefix_type(st.typ, renamed_types)
                pparams = tuple((pn, self._prefix_type(pt, renamed_types)) for pn, pt in st.params)
                param_names = {pn for pn, _ in pparams}
                pexpr = self._prefix_expr(st.expr, renamed_vals, renamed_types, param_names)
                pre = self._prefix_expr(st.requires, renamed_vals, renamed_types, param_names) if st.requires else None
                post = self._prefix_expr(st.ensures, renamed_vals, renamed_types, param_names | {"result"}) if st.ensures else None
                self.imported_stmts.append(replace(st, name=pname, typ=ptyp, params=pparams, expr=pexpr, requires=pre, ensures=post))
                sig = Signature(tuple(t for _, t in pparams), ptyp)
                exports[st.name] = Symbol(Type("Function"), signature=sig, effects=frozenset(st.effects),
                                          parameter_names=tuple(pn for pn, _ in pparams), internal_name=pname)
        for vname, vdef in sub.views.items():
            pname = renamed_vals[vname]
            pparams = tuple((pn, self._prefix_type(pt, renamed_types)) for pn, pt in vdef.params)
            pbody = self._prefix_expr(vdef.body, renamed_vals, renamed_types, {pn for pn, _ in pparams})
            self.views[pname] = ViewDef(pname, pparams, pbody)
            sig = Signature(tuple(t for _, t in pparams), VIEW)
            exports[vname] = Symbol(Type("Function"), signature=sig, effects=frozenset(), is_view=True, internal_name=pname)

        self._new(alias, Symbol(MODULE, b_module=exports))
        return StmtIR("import_b", name=alias, target=raw_path)

    def statement(self, stmt: Stmt) -> StmtIR:
        kind, p = stmt.kind, stmt.parts
        if kind == "permit":
            if self.started_statements or self.permitted_effects is not None:
                raise BError("E_EFFECT", "permit must be the first and only permission declaration")
            declared = p[0]
            if len(declared) != len(set(declared)) or any(x not in ALLOWED_EFFECTS for x in declared):
                raise BError("E_EFFECT", f"Unknown or duplicated permit categories; allowed: {', '.join(sorted(ALLOWED_EFFECTS))}")
            self.permitted_effects = tuple(sorted(declared))
            return StmtIR("permit")
        self.started_statements = True
        if kind == "import_b":
            if p[1] in self.symbols and self.symbols[p[1]].b_module is not None:
                return StmtIR("import_b", name=p[1], target=p[0])
            return self._import_b_module(p[0], p[1])
        if kind == "unit_base":
            for uname in p[0]:
                if uname in self._declared_dims():
                    raise BError("E_UNIT", f"Duplicate unit or currency {uname}")
                self.units[uname] = (uname, 1.0)
            return StmtIR("unit", name=",".join(p[0]))
        if kind == "unit_scale":
            uname, factor, base = p
            if uname in self._declared_dims():
                raise BError("E_UNIT", f"Duplicate unit or currency {uname}")
            if base in self.currencies:
                raise BError("E_CURRENCY", f"Cannot define fixed unit scale on currency {base}")
            if base not in self.units:
                raise BError("E_UNIT", f"Base unit {base} is not declared")
            if factor <= 0.0 or not math.isfinite(factor):
                raise BError("E_UNIT", f"Unit scale factor for {uname} must be finite and positive")
            root_dim, base_scale = self.units[base]
            scale = factor * base_scale
            from .units import UNITS
            if uname in UNITS and root_dim in UNITS:
                known, dimension, offset = UNITS[uname]
                root, root_dimension, root_offset = UNITS[root_dim]
                if dimension != root_dimension or offset != root_offset or not math.isclose(scale, float(known / root), rel_tol=1e-15):
                    raise BError("E_UNIT", f"Declared scale for {uname} contradicts its physical definition in {root_dim}")
            self.units[uname] = (root_dim, scale)
            return StmtIR("unit", name=uname)
        if kind == "currency":
            for cname in p[0]:
                if cname in self._declared_dims():
                    raise BError("E_CURRENCY", f"Duplicate currency or unit {cname}")
                self.currencies.add(cname)
            return StmtIR("currency", name=",".join(p[0]))
        if kind == "record":
            rname = p[0]
            if rname in self._declared_dims():
                raise BError("E_NAME", f"Redefinition of {rname}")
            rec = self.records[rname]
            sig = Signature(tuple(t for _, t in rec.fields), Type(rname))
            self._new(rname, Symbol(Type("Function"), signature=sig, effects=frozenset(), is_record=True, record_name=rname))
            return StmtIR("record", name=rname)
        if kind == "enum":
            ename, raw_variants = p
            if ename in self.enums or ename in self.records or ename in self.symbols or ename in self._declared_dims():
                raise BError("E_NAME", f"Redefinition of {ename}")
            seen_v: set[str] = set()
            variants: list[EnumVariantDef] = []
            for vname, raw_vfields in raw_variants:
                if vname in seen_v:
                    raise BError("E_NAME", f"Duplicate variant {vname} in enum {ename}")
                seen_v.add(vname)
                vfields: list[tuple[str, Type]] = []
                for idx, (fname, ftype_node) in enumerate(raw_vfields):
                    ftype = self._parse_type(ftype_node)
                    if ftype == NONE:
                        raise BError("E_TYPE", f"Enum variant {ename}.{vname} field cannot have type None")
                    vfields.append((fname or f"_{idx}", ftype))
                variants.append(EnumVariantDef(vname, tuple(vfields)))
            edef = EnumDef(ename, tuple(variants))
            self.enums[ename] = edef
            self._new(ename, Symbol(Type("Enum"), enum_name=ename))
            return StmtIR("enum", name=ename)
        if kind == "style":
            sname, parent, raw_props = p
            if parent is not None and "." in parent:
                mod_alias, member = parent.split(".", 1)
                mod_sym = self.symbols.get(mod_alias)
                if mod_sym and mod_sym.b_module and member in mod_sym.b_module and mod_sym.b_module[member].internal_name:
                    parent = mod_sym.b_module[member].internal_name
            sdef, smeta = check_style_decl(self, sname, parent, raw_props)
            self.styles[sname] = sdef
            self.style_meta[sname] = smeta
            self._new(sname, Symbol(STYLE, constant=smeta))
            return StmtIR("style", name=sname)
        if kind == "state":
            for vname, type_node, init_expr in p[0]:
                if vname in self.state_vars or vname in self.symbols:
                    raise BError("E_NAME", f"Redefinition of state variable {vname}")
                vtype = self._parse_type(type_node)
                if vtype == NONE:
                    raise BError("E_TYPE", f"State variable {vname} cannot have type None")
                val = self.infer(init_expr, expected_type=vtype)
                self._check_type(val, vtype, f"state initializer for {vname}")
                init_node = self._widen(val, vtype).node
                self.state_vars[vname] = StateVarDef(vname, vtype, init_node)
                self._new(vname, Symbol(vtype, is_state=True))
            return StmtIR("state")
        if kind == "action":
            aname, parameters, raw_updates = p
            names = [pn for pn, _ in parameters]
            if len(names) != len(set(names)):
                raise BError("E_NAME", f"Duplicate parameter in action {aname}")
            if any(n in self.symbols or n.startswith("_b_") for n in names):
                raise BError("E_NAME", f"Action {aname} parameters cannot shadow existing names")
            types = [self._parse_type(t) for _, t in parameters]
            local = {**self.symbols, **{n: Symbol(t) for n, t in zip(names, types)}}
            updates: list[tuple[str, ExprIR]] = []
            seen_targets: set[str] = set()
            for target_name, rhs_expr in raw_updates:
                if target_name not in self.state_vars:
                    raise BError("E_STATE", f"Action {aname} cannot assign unknown state variable {target_name}")
                if target_name in seen_targets:
                    raise BError("E_STATE", f"Action {aname} assigns {target_name} more than once")
                seen_targets.add(target_name)
                expected_t = self.state_vars[target_name].typ
                val = self.infer(rhs_expr, local, expected_type=expected_t)
                self._check_type(val, expected_t, f"action {aname} assignment to {target_name}")
                updates.append((target_name, self._widen(val, expected_t).node))
            adef = ActionDef(aname, tuple(zip(names, types)), tuple(updates))
            self.actions[aname] = adef
            self._new(aname, Symbol(action_type(tuple(types)), action_params=tuple(types), parameter_names=tuple(names)))
            return StmtIR("action", name=aname)
        if kind == "view":
            vname, parameters, body_expr = p
            names = [pn for pn, _ in parameters]
            if len(names) != len(set(names)):
                raise BError("E_NAME", f"Duplicate parameter in view {vname}")
            if any(n in self.symbols or n.startswith("_b_") for n in names):
                raise BError("E_NAME", f"View {vname} parameters cannot shadow existing names")
            types = [self._parse_type(t) for _, t in parameters]
            sig = Signature(tuple(types), VIEW)
            self._new(vname, Symbol(Type("Function"), signature=sig, effects=frozenset(),
                                    parameter_names=tuple(names), is_view=True))
            local = {**self.symbols, **{n: Symbol(t) for n, t in zip(names, types)}}
            body = self.infer(body_expr, local, expected_type=VIEW)
            self._check_type(body, VIEW, f"view {vname}")
            audit_view_contrast(body.node, self.style_meta)
            self.views[vname] = ViewDef(vname, tuple(zip(names, types)), body.node)
            return StmtIR("view", name=vname, typ=VIEW, expr=body.node, params=tuple(zip(names, types)))
        if kind == "probe":
            pv = self.infer(p[0])
            self._check_type(pv, BOOL, "probe")
            self.probes.append(pv.node)
            return StmtIR("probe", expr=pv.node)
        if kind == "expect":
            path_str, facet, expected_val = p
            parts = path_str.split(".")
            if len(parts) < 2:
                raise BError("E_FALSE_FRIEND", "expect requires an imported alias and member")
            sym = self.symbols.get(parts[0])
            if not sym or sym.type != MODULE or not sym.foreign:
                raise BError("E_FALSE_FRIEND", f"{parts[0]} must be an imported foreign module")
            fullname = sym.foreign + "." + ".".join(parts[1:])
            ref = self.registry.lookup(fullname)
            if ref is None:
                raise BError("E_FALSE_FRIEND", f"No registered foreign symbol {fullname} for expect")
            actual = ref.semantics_dict().get(facet)
            if actual != expected_val:
                raise BError(
                    "E_FALSE_FRIEND",
                    f"Semantic mismatch on {fullname}: expected {facet}={expected_val}, "
                    f"but ecosystem provides {facet}={actual or 'unspecified'}",
                )
            return StmtIR("expect", target=fullname)
        if kind == "adopt":
            fullname, alias = p
            adopted = adopt_python(fullname, alias)
            native = self.statement(adopted.statement)
            if native.effects or not native.declared_pure:
                raise BError("E_ADOPT", "Adopted code must be a pure B function")
            return replace(native, backend="py-source", target=(
                f"py:{fullname}@sha256:{adopted.sha256}"))
        if kind in ("foreign", "foreign_units") and p[0].split(".")[0] in self.opaque:
            path, params, result, facets = p
            owner, *member = path.split(".")
            if len(member) != 1:
                raise BError("E_FOREIGN", f"Declare a method as {owner}.name(...) -> T")
            key = (owner, member[0])
            if key in self.methods:
                raise BError("E_FOREIGN", f"Method {owner}.{member[0]} is declared twice")
            self.methods[key] = Signature(tuple(self._parse_type(t) for t in params), self._parse_type(result))
            self.assumptions.append(f"method {owner}.{member[0]}: signature declared, not behavior proved")
            return StmtIR("foreign", target=f"method:{owner}.{member[0]}")
        if kind == "foreign_on":
            return self._foreign_on(*p)
        if kind in ("foreign", "foreign_units"):
            path, params, result, facets = p
            parts = path.split(".")
            if len(parts) < 2:
                raise BError("E_FOREIGN", "Foreign declaration requires an imported alias and a member")
            sym = self.symbols.get(parts[0])
            if not sym or sym.type != MODULE or not sym.foreign:
                raise BError("E_FOREIGN", f"{parts[0]} must be an imported foreign module")
            fullname = sym.foreign + "." + ".".join(parts[1:])
            sig = Signature(tuple(self._parse_type(t) for t in params), self._parse_type(result))
            existing = self.registry.lookup(fullname)
            if existing:
                # A unit annotation may restate a discovered signature in B's units. It
                # can only restate it: B never overrides what the relative's metadata says.
                known = existing.binding
                if isinstance(known, Signature) and known.supports_declaration(sig) and not facets:
                    return StmtIR("foreign", target=fullname)
                if facets:
                    raise BError("E_FOREIGN", f"A binding already exists for {fullname} with a different signature or semantics")
                choices = known.options if isinstance(known, Overloads) else (known,)
                description = " or ".join(s.describe() for s in choices)
                raise BError("E_FOREIGN", f"{fullname} is known as {description}; "
                             f"the client declares a different signature {sig.describe()}")
            if fullname.startswith(("net:", "go:", "rs:", "cs:", "rust:")):
                raise BError("E_FOREIGN", "Custom declarations require a host adapter; only registered bindings work")
            if any(t in (NONE, MODULE) for t in (*sig.params, sig.result)):
                raise BError("E_TYPE", "Foreign signatures cannot use internal None or Module types")
            if fullname.startswith("js:"):
                jsmeta.check_declaration(sym.foreign[3:], parts[1:], sig)
            self.registry.add(fullname, sig, "user-declaration", dict(facets) if facets else None)
            self.assumptions.append(f"{fullname}({', '.join(map(str, sig.params))}) -> {sig.result}")
            return StmtIR("foreign", target=fullname)
        if kind == "use":
            backend, path, alias = p
            if backend == "py":
                found = inspect_python(path)
                if found.source_kind == "unavailable":
                    raise BError("E_IMPORT", f"Python module {path} is not installed")
                self.registry.add_python_module(path, found)
            elif backend == "js":
                jsmeta.check_target(path)
                for name, sig in jsmeta.CATALOG.get(path, {}).items():
                    key = f"js:{path}.{name}"
                    if not self.registry.lookup(key):
                        self.registry.add(key, sig, jsmeta.provenance(path))
                dts_sigs, _ = jsmeta.discover_dts(path, self.base_dir)
                for name, sig in dts_sigs.items():
                    key = f"js:{path}.{name}"
                    if not self.registry.lookup(key):
                        self.registry.add(key, sig, "dts-auto-discovery")
            elif backend in ("go", "rust", "cs"):
                if backend == "go":
                    from .goadapter import describe as describe_foreign
                elif backend == "cs":
                    from .csadapter import describe as describe_foreign
                else:
                    from .rustadapter import describe as describe_foreign
                found = describe_foreign(path)
                if not found:
                    raise BError("E_IMPORT", f"{backend} package {path} has no function B can type")
                for name, function in found.items():
                    key = f"{backend}:{path}.{name}"
                    if not self.registry.lookup(key):
                        self.registry.add(key, function.signature, f"{backend}-metadata")
            elif backend == "net":
                if not any(k.startswith(f"net:{path}.") for k in self.registry.symbols):
                    raise BError("E_IMPORT", f"No registered .NET metadata for {path}")
            elif backend == "go_catalog":
                backend = "go"
                if not any(k.startswith(f"go:{path}.") for k in self.registry.symbols):
                    raise BError("E_IMPORT", f"No registered Go metadata for {path}")
            elif backend == "rs":
                if not any(k.startswith(f"rs:{path}.") for k in self.registry.symbols):
                    raise BError("E_IMPORT", f"No registered Rust metadata for {path}")
            else:
                raise BError("E_IMPORT", f"Unknown backend {backend}")
            self._new(alias, Symbol(MODULE, foreign=f"{backend}:{path}"))
            return StmtIR("import", name=alias, backend=backend, target=path, effects=("foreign",))
        if kind == "let":
            name, annotation, expr = p
            wanted_hint = self._parse_type(annotation) if annotation is not None else None
            value = self.infer(expr, expected_type=wanted_hint)
            wanted = wanted_hint if wanted_hint is not None else value.type
            if wanted == NONE:
                raise BError("E_TYPE", "A variable cannot be annotated None")
            self._check_type(value, wanted, f"assignment to {name}")
            if wanted.name == "List" and expr.kind == "list":
                for element in expr.parts:
                    self._check_type(self.infer(element), wanted.args[0], f"element of {name}")
            alias = self._foreign_path(expr, self.symbols) if wanted == MODULE else None
            self._new(name, Symbol(wanted, constant=self._at_runtime_constant(value.constant, wanted),
                                   foreign=alias if alias and alias.startswith("js:") else None,
                                   known_fields=value.known_fields if annotation is None else None))
            node = self.guard(value.node, wanted) if annotation is not None else value.node
            return StmtIR("let", name=name, typ=wanted, expr=node,
                          effects=tuple(sorted(expression_effects(node, self.symbols))))
        if kind == "fn":
            name, parameters, result_annotation, expr, declared_pure, raw_pre, raw_post = p
            names = [param_name for param_name, _ in parameters]
            if len(names) != len(set(names)):
                raise BError("E_NAME", f"Duplicate parameter in {name}")
            if any(n in self.symbols or n.startswith("_b_") for n in names):
                raise BError("E_NAME", "Parameters cannot shadow existing names or runtime internals")
            if raw_post is not None and "result" in names:
                raise BError("E_CONTRACT", "result is reserved for the ensures clause")
            types = [self._parse_type(t) for _, t in parameters]
            if result_annotation is not None:
                result_type = self._parse_type(result_annotation)
                signature = Signature(tuple(types), result_type)
                self._new(name, Symbol(Type("Function"), signature=signature, effects=None,
                                       parameter_names=tuple(names)))
                local = {**self.symbols, **{n: Symbol(t) for n, t in zip(names, types)}}
            else:
                local = {**self.symbols, **{n: Symbol(t) for n, t in zip(names, types)}}
                result_type = None
            pre = self._contract(raw_pre, local, set(names), "requires") if raw_pre else None
            if pre is not None:
                contract_restrict(pre, {n for n, t in zip(names, types) if t == INT})
                if contract_constant(pre, {}) is False:
                    raise BError("E_PRECONDITION_EMPTY", "Function requires false for every input")
            body = self.infer(expr, local, expected_type=result_type)
            if result_type is None:
                result_type = body.type
                if result_type == NONE:
                    raise BError("E_TYPE", f"Function {name} cannot infer None return type; annotate Option[...]")
                signature = Signature(tuple(types), result_type)
                self._new(name, Symbol(Type("Function"), signature=signature, effects=None,
                                       parameter_names=tuple(names)))
            else:
                self._check_type(body, result_type, f"return of {name}")
            effects = expression_effects(body.node, local)
            if declared_pure:
                if effects:
                    raise BError("E_EFFECT", f"Function {name} declared pure, but has effects: {', '.join(sorted(effects))}")
                self._pure_captures(body.node, set(names))
            self.symbols[name].effects = effects
            self.symbols[name].requires = pre
            proof = None
            post = None
            if raw_post is not None:
                post_scope = {**local, "result": Symbol(result_type)}
                post = self._contract(raw_post, post_scope, set(names) | {"result"}, "ensures")
            if cases := self.additional_cases.get(name):
                if not declared_pure or result_type != BOOL:
                    raise BError("E_ALSO", f"also requires {name} to declare a pure Bool result")
                self.original_rules[name] = body.node
                body.node = extend_predicate(name, dict(zip(names, types)), cases, pre, post, body.node)
            if post is not None:
                proof = verify_post(pre, body.node, post, dict(zip(names, types)), result_type)
            return StmtIR("fn", name=name, typ=result_type, expr=self.guard(body.node, result_type),
                          params=tuple(zip(names, types)), effects=tuple(sorted(effects)),
                          requires=pre, ensures=post, verification=proof, declared_pure=declared_pure)
        if kind == "library_example":
            call, expected, tolerance, text = p
            actual, wanted = self.infer(call), self.infer(expected)
            operands = [actual.node, wanted.node]
            if tolerance is not None:
                margin = self.infer(tolerance)
                for value, label in ((actual, "result"), (wanted, "expected value"), (margin, "tolerance")):
                    if value.type not in NUMERIC + (ANY,):
                        raise BError("E_TYPE", f"{text}: 'within' needs a numeric {label}, got {value.type}")
                operands.append(margin.node)
            elif actual.type != ANY and not (assignable(wanted.type, actual.type) or assignable(actual.type, wanted.type)):
                raise BError("E_TYPE", f"{text}: the library returns {actual.type}, the example states {wanted.type}")
            text = text.partition("\t")[0]
            self.assumptions.append(f"{text}: checked when the program reaches it, not while type checking")
            effects = expression_effects(actual.node, self.symbols)
            return StmtIR("example_check", expr=ExprIR("example", BOOL, tuple(operands)), target=p[3],
                          effects=tuple(sorted(effects)))
        if kind == "print":
            value = self.infer(p[0])
            return StmtIR("print", expr=value.node,
                          effects=tuple(sorted({"console"} | set(expression_effects(value.node, self.symbols)))))
        if kind == "assert":
            value = self.infer(p[0])
            self._check_type(value, BOOL, "assert")
            if value.constant is False:
                raise BError("E_ASSERT", "Assertion is statically false")
            if value.constant is NOT_CONST:
                self.warn("W_RUNTIME_ASSERT", "Assertion can only be checked while executing")
            return StmtIR("assert", expr=value.node,
                          effects=tuple(sorted(expression_effects(value.node, self.symbols))))
        raise BError("E_INTERNAL", f"Unrecognized statement {kind}")

    def _check_examples(self, program: ProgramIR, parsed) -> None:
        """Every current example is a checked fact about the final program."""
        from .learn import resolve_examples
        from .precedent import call_text, literal
        from .revision_witness import evaluate_scalar
        rows = {}
        for statement in parsed:
            if statement.kind == "example" and "." not in statement.parts[0]:
                rows.setdefault(statement.parts[0], []).append(statement)
        for name, statements in rows.items():
            for arguments, expected in resolve_examples(name, statements):
                known, actual = evaluate_scalar(program, name, arguments, adopted_examples=True)
                if not known:
                    self.warn("W_EXAMPLE_UNCHECKED", f"Cannot evaluate example {call_text(name, arguments)} "
                              "before running")
                elif type(actual) is not type(expected) or actual != expected:
                    raise BError("E_EXAMPLE", f"example {call_text(name, arguments)} == {literal(expected)}, "
                                 f"but the program gives {literal(actual)}")
        for learned in self.learned.values():
            if not learned.determined:
                self.warn("W_EXAMPLES_OPEN", f"{learned.name} is not settled by its examples: "
                          f"{learned.question_text()} Run 'b ask' to answer.")

    def _declare_records(self, parsed: list[Stmt]):
        declarations = {s.parts[0]: s.parts[1] for s in parsed if s.kind == "record"}
        if not declarations:
            return
        units = self._all_dims()
        declared_enums = {s.parts[0] for s in parsed if s.kind == "enum"} | set(self.enums)
        for statement in parsed:
            if statement.kind in ("unit_base", "currency"):
                units.update(statement.parts[0])
            elif statement.kind == "unit_scale":
                units.add(statement.parts[0])

        def resolve_type(node, visiting):
            name, args = node
            if name in declarations:
                if name in visiting:
                    raise BError("E_TYPE", f"Record {name} contains itself")
                resolve(name, visiting)
            for arg in args:
                resolve_type(arg, visiting)

        def resolve(name, visiting):
            if name in self.records:
                return
            fields = []
            for field, annotation in declarations[name]:
                resolve_type(annotation, (*visiting, name))
                typ = from_syntax(
                    self._resolve_type_node(annotation),
                    units=units,
                    records=set(declarations) | set(self.records),
                    opaque=self.opaque,
                    enums=declared_enums,
                )
                if typ == NONE:
                    raise BError("E_TYPE", f"Record field {field} cannot have type None")
                fields.append((field, typ))
            record_type(fields)  # rejects duplicate names before storing the positional order
            self.records[name] = RecordDef(name, tuple(fields))

        for name in declarations:
            resolve(name, ())

    def compile(self, source: str, *, conditional_guarantees: bool = True) -> Compiled:
        try:
            parsed = parse(source)
        except LarkError as exc:
            raise BError("E_SYNTAX", str(exc)) from exc
        self.methods = {}
        self.catching = {}
        for statement in parsed:
            if statement.kind == "foreign_type":
                name, path = statement.parts
                if name in self.opaque or name in KNOWN or name in ("List", "Dict", "Option", "Record", "Opaque"):
                    raise BError("E_TYPE", f"Type {name} is already defined")
                self.opaque.add(name)
        declared = {}
        for statement in parsed:
            if statement.kind == "record":
                name, fields = statement.parts
                if name in declared or name in self.opaque or name in KNOWN or name in ("List", "Dict", "Option", "Record"):
                    raise BError("E_TYPE", f"Type {name} is already defined")
                declared[name] = fields

        from .learn import expand
        parsed, self.learned = expand(parsed)
        from .library_examples import to_checks
        from .units import BORROWED, check as check_units
        parsed = check_units(to_checks(parsed))
        for unit, provenance in sorted(BORROWED.items()):
            self.assumptions.append(f"unit {unit} from {provenance}: definition borrowed, not checked by B")
        for statement in parsed:
            if statement.kind == "import_b":
                self._import_b_module(statement.parts[0], statement.parts[1])
        self._declare_records(parsed)
        self.additional_cases = additional_cases(parsed)
        declarations = {"next", "also", "example", "domain", "group", "know", "foreign_type"}
        local_statements = tuple(self.statement(s) for s in parsed if s.kind not in declarations)
        statements = tuple(self.imported_stmts) + local_statements
        detected = tuple(sorted(set().union(*(statement_effects(s) for s in statements))))
        if self.permitted_effects is not None:
            denied = set(detected) - set(self.permitted_effects)
            if denied:
                raise BError("E_EFFECT", f"Program uses forbidden effects: {', '.join(sorted(denied))}")
        units_ir = tuple((n, b, s) for n, (b, s) in sorted(self.units.items()))
        program = ProgramIR(
            statements, self.registry.export(self.used_foreign),
            tuple(self.assumptions), permitted_effects=self.permitted_effects,
            detected_effects=detected,
            records=tuple(self.records.values()),
            units=units_ir,
            currencies=tuple(sorted(self.currencies)),
            probes=tuple(self.probes),
            enums=tuple(self.enums.values()),
            styles=tuple(self.styles.values()),
            state_vars=tuple(self.state_vars.values()),
            actions=tuple(self.actions.values()),
            views=tuple(self.views.values()),
        )
        if any(s.kind == "example" for s in parsed):
            self._check_examples(program, parsed)
        if self.additional_cases:
            from .preservation import validate_preservation
            validate_preservation(program, [s for s in parsed if s.kind == "also"])
            from .precedent import validate_likeness
            for code, message in validate_likeness(program, self.original_rules,
                                                   [s for s in parsed if s.kind == "also"]):
                self.warn(code, message)
        analysis = analyze(program, conditional_guarantees=conditional_guarantees)
        upgraded = {}
        for item in analysis.obligations:
            if item.kind == "ensures" and item.status == "proved":
                if item.proof_method == "affine-equality":
                    upgraded[item.caller] = "proved-affine"
                elif item.proof_method == "conditional-guarantee":
                    upgraded[item.caller] = "proved-conditional"
                else:
                    upgraded[item.caller] = "proved-composition" if item.dependencies else "proved-interval"
            elif item.kind in ("ensures", "requires") and item.status != "proved":
                code = "W_RUNTIME_POSTCONDITION" if item.kind == "ensures" else "W_RUNTIME_PRECONDITION"
                self.warn(code, item.describe())
        statements = tuple(
            replace(s, verification=upgraded[s.name])
            if s.op == "fn" and s.name in upgraded and s.verification == "runtime-check" else s
            for s in statements
        )
        program = replace(program, statements=statements)
        optimized = optimize(program)
        python_module = PythonLowerer().lower(optimized.program)
        result = Compiled(ast.unparse(python_module) + "\n", compile(python_module, "<B>", "exec"),
                          self.diagnostics, self.assumptions, program, optimized.program, optimized.folds, analysis)
        targets = [s.parts[0] for s in parsed if s.kind == "next"]
        if targets:
            handoff = materialize(source)
            try:
                revised = Compiler(base_dir=self.base_dir).compile(handoff.source, conditional_guarantees=conditional_guarantees)
            except BError as error:
                raise BError(error.code, f"Pending handoff: {error.message}") from error
            validate_rewrite(result.ir, revised.ir, targets, self.additional_cases)
            for obligation in revised.analysis.obligations:
                if obligation.status == "refuted" and obligation not in result.analysis.obligations:
                    raise BError("E_HANDOFF", f"Pending handoff: {obligation.describe()}")
            for diagnostic in revised.diagnostics:
                if diagnostic not in result.diagnostics:
                    self.warn(diagnostic.code, f"Pending handoff: {diagnostic.message}")
            result.handoff = handoff
            result.pending_analysis = revised.analysis
        return result


def compile_b(source: str, strict: bool = False, *, conditional_guarantees: bool = True,
              base_dir: Path | None = None) -> Compiled:
    try:
        result = Compiler(base_dir=base_dir).compile(source, conditional_guarantees=conditional_guarantees)
    except RecursionError as exc:
        raise BError("E_DEPTH", "Program exceeds the compiler's nesting capacity. "
                     "Split deeply nested expressions or long decision tables into smaller functions.") from exc
    if strict and result.diagnostics:
        raise BError("E_STRICT", "Unresolved checks: " + "; ".join(d.code for d in result.diagnostics))
    return result


def parse_postcondition(text: str, fn: StmtIR) -> ExprIR:
    """Type-check an independently supplied assertion in this function's result scope."""
    if any(name == "result" for name, _ in fn.params):
        raise BError("E_EXPECT", "A parameter named result conflicts with the return value")
    try:
        statements = parse("assert " + text)
    except LarkError as exc:
        raise BError("E_EXPECT", "Expected one B postcondition expression") from exc
    if len(statements) != 1 or statements[0].kind != "assert":
        raise BError("E_EXPECT", "Expected one B postcondition expression")
    scope = {name: Symbol(typ) for name, typ in fn.params}
    scope["result"] = Symbol(fn.typ)
    return Compiler()._contract(statements[0].parts[0], scope, set(scope), "expected postcondition")
