"""Conservative, non-evaluating extraction of Python annotations and overloads.

This reads a module's adjacent .pyi when present, otherwise its .py source.
Preview also accepts sibling stub packages and stubs for compiled extensions.
Only functions whose entire relevant signatures B understands are registered;
no annotations are executed. Python's configured import finders are trusted.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from dataclasses import dataclass
from importlib.machinery import EXTENSION_SUFFIXES, ModuleSpec, PathFinder
from pathlib import Path

from .types import ANY, BOOL, FLOAT, INT, TEXT, NONE, Type, Signature, Overloads, Binding, option


@dataclass(frozen=True)
class Discovery:
    signatures: dict[str, Binding]
    source: str | None
    source_kind: str
    skipped: dict[str, str]
    reexports: dict[str, Binding] = None  # type: ignore[assignment]
    class_methods: dict[str, dict[str, Binding]] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.reexports is None:
            object.__setattr__(self, "reexports", {})
        if self.class_methods is None:
            object.__setattr__(self, "class_methods", {})


def find_module_spec(module: str) -> ModuleSpec | None:
    """Locate installed modules without importing a target or any parent."""
    root, *children = module.split(".")
    if not all(piece.isidentifier() for piece in (root, *children)):
        return None
    try:
        # An installed module may already be present under an alias (os.path).
        # Checking the cache directly avoids an import of its apparent parent.
        if module in sys.modules:
            return getattr(sys.modules[module], "__spec__", None)
        # The normal top-level lookup honors built-ins and editable installs.
        spec = importlib.util.find_spec(root)
        parent = root
        for child in children:
            if spec is None or spec.submodule_search_locations is None:
                return None
            locations = spec.submodule_search_locations
            qualified = f"{parent}.{child}"
            try:
                spec = PathFinder.find_spec(qualified, locations)
            except KeyError as error:
                # CPython's nested namespace path expects an imported parent
                # in sys.modules. Inspect the same explicit locations using the
                # leaf name. Only its origin and search locations are consumed.
                if error.args != (parent,):
                    raise
                spec = PathFinder.find_spec(child, locations)
            parent = qualified
        return spec
    except (ValueError, ImportError, AttributeError):
        return None


def _dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else None
    return None


def _newtype_factories(tree: ast.Module) -> dict[str, int]:
    """Recognize only explicit, unambiguous imports of the typing constructor."""
    candidates: dict[str, tuple[str, int]] = {}
    typing_bases = {"typing", "typing_extensions"}
    bindings: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for item in node.names:
                if item.name == "*":
                    return {}  # An unknown import could shadow any factory.
                local = item.asname or item.name.split(".")[0]
                bindings[local] = bindings.get(local, 0) + 1
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bindings[node.id] = bindings.get(node.id, 0) + 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler,
                               ast.MatchAs, ast.MatchStar)) and node.name:
            bindings[node.name] = bindings.get(node.name, 0) + 1
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bindings[node.rest] = bindings.get(node.rest, 0) + 1
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and not node.level and node.module in typing_bases:
            for item in node.names:
                if item.name == "NewType":
                    local = item.asname or item.name
                    candidates[local] = (local, node.lineno)
        elif isinstance(node, ast.Import):
            for item in node.names:
                if item.name in typing_bases:
                    local = item.asname or item.name
                    candidates[local] = (f"{local}.NewType", node.lineno)
    written_attributes = {_dotted(n) for n in ast.walk(tree)
                          if isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del))}
    return {call: line for local, (call, line) in candidates.items()
            if bindings.get(local) == 1 and call not in written_attributes}


def _extract_type_env(tree: ast.Module) -> dict[str, Type]:
    """Resolve supported aliases without importing or evaluating the provider."""
    env: dict[str, Type] = {}
    factories = _newtype_factories(tree) if ALLOW_SCALAR_NEWTYPE_DISCOVERY else {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            tname = node.targets[0].id
            val = node.value
            if isinstance(val, ast.Call) and _dotted(val.func) in ("TypeVar", "typing.TypeVar"):
                bound = ANY
                for kw in val.keywords:
                    if kw.arg == "bound":
                        parsed = _annotation(kw.value, env)
                        if parsed is not None:
                            bound = parsed
                env[tname] = bound
            elif isinstance(val, ast.Call) and _dotted(val.func) in factories:
                if (factories[_dotted(val.func)] < val.lineno and len(val.args) == 2 and not val.keywords
                        and isinstance(val.args[0], ast.Constant) and val.args[0].value == tname):
                    base = _annotation(val.args[1], env)
                    if base in (INT, FLOAT, BOOL, TEXT):
                        env[tname] = base
            else:
                parsed = _annotation(val, env)
                if parsed is not None and parsed != NONE:
                    env[tname] = parsed
        elif hasattr(ast, "TypeAlias") and isinstance(node, ast.TypeAlias) and isinstance(node.name, ast.Name):
            parsed = _annotation(node.value, env)
            if parsed is not None and parsed != NONE:
                env[node.name.id] = parsed
    return env


def _flatten_union(expr: ast.expr) -> list[ast.expr] | None:
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
        left = _flatten_union(expr.left) or [expr.left]
        right = _flatten_union(expr.right) or [expr.right]
        return left + right
    return None


def _annotation(expr: ast.expr | None, env: dict[str, Type] | None = None) -> Type | None:
    """Only recognize precisely known forms, never evaluate annotations."""
    if expr is None:
        return None
    if isinstance(expr, ast.Constant) and expr.value is None:
        return NONE
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        # PEP 484 stringified annotation: parse safely as AST expression only.
        try:
            inner = ast.parse(expr.value, mode="eval").body
        except SyntaxError:
            return None
        return _annotation(inner, env)
    names = {
        "int": INT, "builtins.int": INT, "SupportsInt": INT, "typing.SupportsInt": INT,
        "SupportsIndex": INT, "typing.SupportsIndex": INT, "numbers.Integral": INT,
        "float": FLOAT, "builtins.float": FLOAT, "SupportsFloat": FLOAT, "typing.SupportsFloat": FLOAT,
        "numbers.Real": FLOAT, "numbers.Number": FLOAT,
        "bool": BOOL, "builtins.bool": BOOL,
        "str": TEXT, "builtins.str": TEXT,
        "None": NONE, "types.NoneType": NONE,
        "Any": ANY, "typing.Any": ANY,
    }
    name = _dotted(expr)
    if name in names:
        return names[name]
    if env and name in env:
        return env[name]
    flat = _flatten_union(expr)
    if flat is not None:
        parsed = [_annotation(item, env) for item in flat]
        if any(p is None for p in parsed):
            return None
        non_none = [p for p in parsed if p != NONE]
        has_none = len(non_none) < len(parsed)
        if not non_none:
            return NONE
        uniq = list(dict.fromkeys(non_none))
        if len(uniq) == 1:
            base = uniq[0]
        elif set(uniq) == {INT, FLOAT}:
            base = FLOAT
        else:
            return None
        return option(base) if has_none else base
    if isinstance(expr, ast.Subscript):
        origin = _dotted(expr.value)
        if origin in (
            "list", "typing.List", "List",
            "Sequence", "typing.Sequence", "collections.abc.Sequence",
            "MutableSequence", "typing.MutableSequence", "collections.abc.MutableSequence",
            "Iterable", "typing.Iterable", "collections.abc.Iterable",
            "Collection", "typing.Collection", "collections.abc.Collection",
            "set", "typing.Set", "Set", "frozenset", "typing.FrozenSet", "FrozenSet",
            "AbstractSet", "typing.AbstractSet", "collections.abc.Set",
        ):
            member = _annotation(expr.slice, env)
            return Type("List", (member,)) if member not in (None, NONE) else None
        if origin in ("tuple", "typing.Tuple", "Tuple"):
            if isinstance(expr.slice, ast.Tuple) and len(expr.slice.elts) == 2:
                second = expr.slice.elts[1]
                if isinstance(second, ast.Constant) and second.value is Ellipsis:
                    member = _annotation(expr.slice.elts[0], env)
                    return Type("List", (member,)) if member not in (None, NONE) else None
            return None
        if origin in (
            "dict", "typing.Dict", "Dict",
            "Mapping", "typing.Mapping", "collections.abc.Mapping",
            "MutableMapping", "typing.MutableMapping", "collections.abc.MutableMapping",
        ):
            if not isinstance(expr.slice, ast.Tuple) or len(expr.slice.elts) != 2:
                return None
            key, value = (_annotation(x, env) for x in expr.slice.elts)
            return Type("Dict", (TEXT, value)) if key == TEXT and value not in (None, NONE) else None
        if origin in ("Optional", "typing.Optional"):
            inner = _annotation(expr.slice, env)
            return option(inner) if inner not in (None, NONE) else None
        if origin in ("Union", "typing.Union"):
            elts = expr.slice.elts if isinstance(expr.slice, ast.Tuple) else [expr.slice]
            parsed = [_annotation(x, env) for x in elts]
            if any(p is None for p in parsed):
                return None
            non_none = [p for p in parsed if p != NONE]
            has_none = len(non_none) < len(parsed)
            if not non_none:
                return NONE
            uniq = list(dict.fromkeys(non_none))
            if len(uniq) == 1:
                base = uniq[0]
            elif set(uniq) == {INT, FLOAT}:
                base = FLOAT
            else:
                return None
            return option(base) if has_none else base
        if origin in ("Literal", "typing.Literal"):
            elts = expr.slice.elts if isinstance(expr.slice, ast.Tuple) else [expr.slice]
            if elts and all(isinstance(x, ast.Constant) for x in elts):
                vals = [x.value for x in elts]  # type: ignore[attr-defined]
                if all(type(v) is str for v in vals):
                    return TEXT
                if all(type(v) is bool for v in vals):
                    return BOOL
                if all(type(v) is int for v in vals):
                    return INT
            return None
        if origin in ("Annotated", "typing.Annotated"):
            if isinstance(expr.slice, ast.Tuple) and expr.slice.elts:
                return _annotation(expr.slice.elts[0], env)
            return None
    return None


ALLOW_ASYNC_PYTHON_DISCOVERY = False
ALLOW_SCALAR_NEWTYPE_DISCOVERY = False
ALLOW_PYTHON_STUB_DISCOVERY = False


def _parameter_annotation(expr: ast.expr | None, env: dict[str, Type] | None) -> Type | None:
    parsed = _annotation(expr, env)
    if parsed is not None or not ALLOW_PYTHON_STUB_DISCOVERY or expr is None:
        return parsed
    # A function accepting either text or bytes accepts every Bee Text.
    # This is sound only for an input parameter, never for a return value
    # or a mutable container of such values. No implicit encoding occurs.
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        try:
            expr = ast.parse(expr.value, mode="eval").body
        except SyntaxError:
            return None
    if (isinstance(expr, ast.Subscript) and _dotted(expr.value) in ("Union", "typing.Union")
            and isinstance(expr.slice, ast.Tuple)):
        members = expr.slice.elts
    else:
        members = _flatten_union(expr)
    if members:
        names = {_dotted(item) for item in members}
        strings = {"str", "builtins.str"}
        binary = {"bytes", "builtins.bytes", "bytearray", "builtins.bytearray"}
        if names & strings and names & binary and names <= strings | binary:
            return TEXT
    return None


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef, env: dict[str, Type] | None = None,
               *, drop_first: bool = False, allow_async: bool = False) -> Signature | None:
    if isinstance(node, ast.AsyncFunctionDef) and not allow_async:
        return None
    a = node.args
    if a.vararg or a.kwarg:
        return None
    # Keyword-only parameters are allowed when ALL of them have defaults
    # (so calling the function with positional arguments is valid in Python).
    if a.kwonlyargs and any(d is None for d in a.kw_defaults):
        return None
    params = [*a.posonlyargs, *a.args]
    if drop_first:
        if not params:
            return None
        params = params[1:]
    types = tuple(_parameter_annotation(arg.annotation, env) for arg in params)
    result = _annotation(node.returns, env)
    if result is None or any(t is None or t == NONE for t in types):
        return None
    min_arity = max(0, len(params) - len(a.defaults))
    return Signature(types, result, min_arity=min_arity)  # type: ignore[arg-type]


def _is_overload(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(_dotted(d) in ("overload", "typing.overload") for d in node.decorator_list)


def _extract_group_binding(group: list[ast.FunctionDef | ast.AsyncFunctionDef],
                           env: dict[str, Type], *, drop_first: bool = False, allow_async: bool = False) -> tuple[Binding | None, str | None]:
    overloads = [n for n in group if _is_overload(n)]
    ordinary = [n for n in group if not _is_overload(n)]
    if overloads:
        if len(ordinary) > 1 or any(
            len(n.decorator_list) != 1 or _dotted(n.decorator_list[0]) not in ("overload", "typing.overload")
            for n in overloads
        ):
            return None, "unsupported overload decorators or repeated implementation"
        if ordinary and any(n.decorator_list for n in ordinary):
            return None, "decorated implementation may change call behavior"
        choices = [_signature(n, env, drop_first=drop_first) for n in overloads]
        if len(choices) < 2 or any(sig is None for sig in choices):
            return None, "incomplete or unsupported overload signatures"
        return Overloads(tuple(choices)), None  # type: ignore[arg-type]
    if len(group) != 1:
        return None, "repeated definition"
    node = group[0]
    if node.decorator_list:
        return None, "decorated function may change call behavior"
    sig = _signature(node, env, drop_first=drop_first, allow_async=allow_async)
    if sig is None:
        return None, "unsupported or missing annotation"
    return sig, None


def _resolve_relative_module(current_module: str, is_pkg: bool, level: int, mod: str | None) -> str | None:
    if level == 0:
        return mod
    parts = current_module.split(".")
    base = parts if is_pkg else parts[:-1]
    up = level - 1
    if up > len(base):
        return None
    prefix = base[:len(base) - up] if up else base
    if mod:
        prefix = [*prefix, *mod.split(".")]
    return ".".join(prefix) if prefix else None


def _preview_stub(module: str, spec: ModuleSpec, src: Path) -> Path | None:
    """Resolve declarations from the installation that actually owns the import."""
    parts = module.split(".")
    package = spec.submodule_search_locations is not None
    stem = "__init__" if package else parts[-1]
    native = any(src.name == stem + suffix for suffix in EXTENSION_SUFFIXES)
    if not native and src.name not in (stem + ".py", stem + ".pyi"):
        return None  # Built-in, alias, or a loader with an unknown layout.
    if native:
        direct = src.with_name(stem + ".pyi")
        if direct.is_file():
            return direct
    if native and not package:
        # Some wheels place module.abi3.so beside module/__init__.pyi.
        nested = src.parent / stem / "__init__.pyi"
        if nested.is_file():
            return nested

    # A standalone stub package (e.g. psutil-stubs) must be a sibling
    # of the resolved library. Never borrow declarations from a second
    # installation on sys.path, or mistake stubs alone for a runtime.
    base = src.parent
    for part in reversed(parts if package else parts[:-1]):
        if base.name != part:
            return None
        base = base.parent
    tree = base / (parts[0] + "-stubs")
    if len(parts) == 1:
        candidate = tree / "__init__.pyi"
    elif package:
        candidate = tree.joinpath(*parts[1:], "__init__.pyi")
    else:
        candidate = tree.joinpath(*parts[1:]).with_suffix(".pyi")
    return candidate if candidate.is_file() else None


def inspect_python(module_path: str, *, _depth: int = 0) -> Discovery:
    """Extract static declarations without running package initializers."""
    spec = find_module_spec(module_path)
    if spec is None:
        return Discovery({}, None, "unavailable", {})
    origin = spec.origin
    if not origin:
        return Discovery({}, None, "binary-or-namespace", {})
    src = Path(origin)
    source = src.suffix in (".py", ".pyi")
    adjacent = src.with_suffix(".pyi") if source else None
    candidate = adjacent if adjacent and adjacent.is_file() else None
    if candidate is None and ALLOW_PYTHON_STUB_DISCOVERY:
        candidate = _preview_stub(module_path, spec, src)
    if candidate is None:
        if not source:
            return Discovery({}, None, "binary-or-namespace", {})
        candidate = src
    try:
        tree = ast.parse(candidate.read_text(encoding="utf-8"), filename=str(candidate))
    except (OSError, SyntaxError, UnicodeError) as e:
        return Discovery({}, str(candidate), "unreadable", {"<module>": type(e).__name__})

    type_env = _extract_type_env(tree)
    groups: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    class_methods: dict[str, dict[str, Binding]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            groups.setdefault(node.name, []).append(node)
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            mgroups: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("_"):
                    mgroups.setdefault(item.name, []).append(item)
            found_m: dict[str, Binding] = {}
            for mname, mgroup in mgroups.items():
                is_static = any(
                    any(_dotted(d) == "staticmethod" for d in fn.decorator_list)
                    for fn in mgroup
                )
                if is_static:
                    # Drop @staticmethod decorator for signature extraction
                    if len(mgroup) == 1 and len(mgroup[0].decorator_list) == 1:
                        sig = _signature(mgroup[0], type_env, drop_first=False)
                        if sig is not None:
                            found_m[mname] = sig
                else:
                    binding, _ = _extract_group_binding(mgroup, type_env, drop_first=True)
                    if binding is not None:
                        found_m[mname] = binding
            if found_m:
                class_methods[node.name] = found_m

    signatures: dict[str, Binding] = {}
    skipped: dict[str, str] = {}
    for name, group in groups.items():
        binding, err = _extract_group_binding(group, type_env, allow_async=ALLOW_ASYNC_PYTHON_DISCOVERY)
        if binding is not None:
            signatures[name] = binding
        elif err is not None:
            skipped[name] = err

    reexports: dict[str, Binding] = {}
    if _depth < 2:
        is_pkg = src.name in ("__init__.py", "__init__.pyi")
        if ALLOW_PYTHON_STUB_DISCOVERY and not source:
            is_pkg = spec.submodule_search_locations is not None
        sub_cache: dict[str, Discovery] = {}
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom):
                continue
            target_mod = _resolve_relative_module(module_path, is_pkg, node.level, node.module)
            if not target_mod or target_mod == module_path:
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                exported = alias.asname or alias.name
                if exported.startswith("_") or exported in signatures or exported in reexports:
                    continue
                if target_mod not in sub_cache:
                    sub_cache[target_mod] = inspect_python(target_mod, _depth=_depth + 1)
                sub = sub_cache[target_mod]
                if alias.name in sub.signatures:
                    reexports[exported] = sub.signatures[alias.name]
                elif alias.name in sub.reexports:
                    reexports[exported] = sub.reexports[alias.name]

    return Discovery(
        signatures,
        str(candidate),
        "pyi" if candidate.suffix == ".pyi" else "py",
        skipped,
        reexports=reexports,
        class_methods=class_methods,
    )
