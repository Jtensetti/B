"""Static Node signatures, including declaration discovery for the Preview worker."""
import json
import os
import re
from pathlib import Path

from .types import ANY, BError, BOOL, FLOAT, INT, NONE, TEXT, Signature, Type, option

POSIX = "node:path/posix"
# The edition loader sets this switch only on its staged Preview metadata.
ALLOW_PACKAGE_SUBPATHS = False
CATALOG = {
    POSIX: {
        name: Signature((TEXT,) * arity, TEXT)
        for name, arity in (("basename", 1), ("dirname", 1), ("extname", 1),
                            ("normalize", 1), ("join", 2), ("relative", 2))
    },
    "semver": {
        "satisfies": Signature((TEXT, TEXT), BOOL),
        "compare": Signature((TEXT, TEXT), INT),
        "valid": Signature((TEXT,), option(TEXT)),
        "maxSatisfying": Signature((Type("List", (TEXT,)), TEXT), option(TEXT)),
        "minSatisfying": Signature((Type("List", (TEXT,)), TEXT), option(TEXT)),
        "clean": Signature((TEXT,), option(TEXT)),
        "validRange": Signature((TEXT,), option(TEXT)),
        "prerelease": Signature((TEXT,), option(Type("List", (ANY,)))),
        "gt": Signature((TEXT, TEXT), BOOL),
        "gte": Signature((TEXT, TEXT), BOOL),
        "lt": Signature((TEXT, TEXT), BOOL),
        "lte": Signature((TEXT, TEXT), BOOL),
        "eq": Signature((TEXT, TEXT), BOOL),
        "major": Signature((TEXT,), INT),
        "minor": Signature((TEXT,), INT),
        "patch": Signature((TEXT,), INT),
        "sort": Signature((Type("List", (TEXT,)),), Type("List", (TEXT,))),
        "rsort": Signature((Type("List", (TEXT,)),), Type("List", (TEXT,))),
        "diff": Signature((TEXT, TEXT), option(TEXT)),
        "inc": Signature((TEXT, TEXT), option(TEXT)),
        "intersects": Signature((TEXT, TEXT), BOOL),
    },
    "fastest-levenshtein": {
        "distance": Signature((TEXT, TEXT), INT),
        "closest": Signature((TEXT, Type("List", (TEXT,))), TEXT),
    },
}
_PACKAGE = re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*")
_DTS_FN = re.compile(
    r"(?:export\s+(?:declare\s+)?|(?<=^)[ \t]*)function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(([^)]*)\)\s*:\s*([^;\n{]+)",
    re.M,
)


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(text):
        if ch in "(<[{":
            depth += 1
        elif ch in ")>]}":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            parts.append(text[start:idx].strip())
            start = idx + 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_ts_type(raw: str) -> Type | None:
    t = raw.strip()
    if not t:
        return None
    if t.startswith("readonly "):
        t = t[len("readonly "):].strip()
    if t.startswith("(") and t.endswith(")"):
        t = t[1:-1].strip()
    # Union types (handle T | null | undefined -> Option[T])
    union_parts = _split_top_level(t, "|")
    if len(union_parts) > 1:
        has_nullish = any(p in ("null", "undefined") for p in union_parts)
        rest = [p for p in union_parts if p not in ("null", "undefined")]
        if not rest:
            return NONE
        parsed = [_parse_ts_type(p) for p in rest]
        if any(p is None for p in parsed):
            return None
        uniq = list(dict.fromkeys(parsed))
        if len(uniq) == 1:
            base = uniq[0]
            assert base is not None
            return option(base) if has_nullish else base
        return None
    # Array shorthand T[]
    if t.endswith("[]"):
        inner = _parse_ts_type(t[:-2])
        return Type("List", (inner,)) if inner not in (None, NONE) else None
    scalars = {
        "string": TEXT,
        "number": FLOAT,
        "boolean": BOOL,
        "void": NONE,
        "null": NONE,
        "undefined": NONE,
        "any": ANY,
        "unknown": ANY,
    }
    if t in scalars:
        return scalars[t]
    m = re.match(r"^(Array|ReadonlyArray)\s*<(.+)>$", t)
    if m:
        inner = _parse_ts_type(m.group(2))
        return Type("List", (inner,)) if inner not in (None, NONE) else None
    m = re.match(r"^Record\s*<(.+)>$", t)
    if m:
        args = _split_top_level(m.group(1), ",")
        if len(args) == 2 and args[0] == "string":
            val = _parse_ts_type(args[1])
            return Type("Dict", (TEXT, val)) if val not in (None, NONE) else None
    return None


def _collect_export_types(obj: object, out: list[str]) -> None:
    if isinstance(obj, dict):
        if isinstance(obj.get("types"), str):
            out.append(obj["types"])
        for k in (".", "import", "require", "default"):
            if k in obj:
                _collect_export_types(obj[k], out)


def _locate_dts_file(module: str, search_dir: Path | None = None) -> Path | None:
    if module == POSIX:
        return None
    roots: list[Path] = []
    if search_dir is not None:
        roots.extend([search_dir, *search_dir.parents])
    prog_dir = os.environ.get("B_PROGRAM_DIR")
    if prog_dir:
        p = Path(prog_dir).resolve()
        roots.extend([p, *p.parents])
    cwd = Path.cwd().resolve()
    roots.extend([cwd, *cwd.parents])
    seen: set[Path] = set()
    types_pkg = f"@types/{module.lstrip('@').replace('/', '__')}"
    for base in roots:
        if base in seen:
            continue
        seen.add(base)
        nm = base / "node_modules"
        if not nm.is_dir():
            continue
        for pkg_dir in (nm / module, nm / types_pkg):
            if not pkg_dir.is_dir():
                continue
            pkg_json = pkg_dir / "package.json"
            if pkg_json.is_file():
                try:
                    meta = json.loads(pkg_json.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    meta = {}
                candidates: list[str] = []
                for field in ("types", "typings"):
                    if isinstance(meta.get(field), str):
                        candidates.append(meta[field])
                if "exports" in meta:
                    _collect_export_types(meta["exports"], candidates)
                for rel in candidates:
                    f = (pkg_dir / rel).resolve()
                    if f.is_file():
                        return f
            idx = pkg_dir / "index.d.ts"
            if idx.is_file():
                return idx
    return None


def _export_branch(exports, key):
    """Select an exact or single-star package export before reading its types."""
    if not isinstance(exports, dict) or not any(k.startswith(".") for k in exports):
        return (exports, "") if key == "." else (None, "")
    if key in exports:
        return exports[key], ""
    matches = []
    for pattern in exports:
        if pattern.count("*") != 1:
            continue
        prefix, suffix = pattern.split("*")
        if key.startswith(prefix) and key.endswith(suffix) and len(key) > len(prefix) + len(suffix):
            matches.append((len(prefix), len(pattern), pattern))
    if not matches:
        return None, ""
    _, _, pattern = max(matches)
    prefix, suffix = pattern.split("*")
    return exports[pattern], key[len(prefix):len(key) - len(suffix)]


def _conditional_entry(branch, mode):
    """Match the worker's require-first lookup. Keep types on that branch only."""
    if isinstance(branch, str):
        return branch, None
    if isinstance(branch, dict):
        for condition, target in branch.items():
            if condition in (mode, "node", "node-addons", "module-sync", "default"):
                if target is None:
                    break
                entry, types = _conditional_entry(target, mode)
                if entry:
                    return entry, types or branch.get("types")
    return None, None


def _declaration_path(directory, relative):
    if not isinstance(relative, str) or not relative.endswith((".d.ts", ".d.mts", ".d.cts")):
        return None
    if relative.startswith("./"):
        relative = relative[2:]
    if ("\\" in relative or ":" in relative or "\x00" in relative or
            any(p.lower() in ("", ".", "..", "node_modules") for p in relative.split("/"))):
        return None
    try:
        path = (directory / relative).resolve()
        if path.is_relative_to(directory.resolve()) and path.is_file():
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _entry_declarations(entry):
    if not isinstance(entry, str):
        return []
    for suffix, declaration in ((".cjs", ".d.cts"), (".mjs", ".d.mts"), (".js", ".d.ts")):
        if entry.endswith(suffix):
            return [entry[:-len(suffix)] + declaration]
    return [entry + ".d.ts", entry + "/index.d.ts"]


def preview_declaration(module: str, search_dir: Path | None = None) -> tuple[str, Path] | None:
    """Find the installed package and file supplying a Preview signature, also used when sealing."""
    root = package_root(module, allow_subpaths=True)
    if not root:
        return None
    # Match the source anchor. A staged check must not fall through to
    # the caller's working directory or a second copy of the same package.
    start = (search_dir or Path(os.environ.get("B_PROGRAM_DIR") or ".")).resolve()
    subpath = module[len(root):].lstrip("/")
    key = "./" + subpath if subpath else "."
    for package in (root, f"@types/{root.lstrip('@').replace('/', '__')}"):
        directory = next((base / "node_modules" / package for base in (start, *start.parents)
                          if base.name != "node_modules" and (base / "node_modules" / package).is_dir()), None)
        if directory is None:
            continue
        manifest = directory / "package.json"
        try:
            meta = json.loads(manifest.read_text(encoding="utf-8-sig")) if manifest.is_file() else {}
        except (OSError, ValueError):
            return None
        if not isinstance(meta, dict):
            return None
        candidates = []
        if "exports" in meta and meta["exports"] is not None:
            branch, capture = _export_branch(meta["exports"], key)
            entry, types = _conditional_entry(branch, "require")
            if entry is None:
                entry, types = _conditional_entry(branch, "import")
            if entry is None or not entry.startswith("./"):
                return None
            if types is not None:
                if isinstance(types, str):
                    path = _declaration_path(directory, types.replace("*", capture))
                    if path:
                        return package, path
                # A broken type reference must not pick a different API.
                return None
            entry = entry.replace("*", capture)
        else:
            entry = subpath or meta.get("main")
        if not subpath:
            candidates.extend((meta.get("types"), meta.get("typings")))
        candidates.extend(_entry_declarations(entry))
        if not subpath:
            candidates.append("index.d.ts")
        for relative in candidates:
            path = _declaration_path(directory, relative)
            if path:
                return package, path
    return None


# Keep declaration discovery independent of Node and the TypeScript compiler.
# Only top-level signatures are callable. A namespace, class, comment or quoted
# example must never register its methods as public module exports.
_DTS_TOKEN = re.compile(
    r"(?P<exports>\bexport\s*\{[^{};]*\})(?!\s*from\b)(?=\s*(?:;|$))|"
    r"""/\*.*?\*/|//[^\n]*|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|[{}]""", re.S | re.M)
_ID = r"[A-Za-z_$][A-Za-z0-9_$]*"
_DTS_CALLABLE = re.compile(
    rf"(?:^|(?<=;))[ \t]*(?P<export>export\s+)?(?P<default>default\s+)?(?:declare\s+)?"
    rf"(?:function\b(?:\s+(?P<name>{_ID}))?|(?:const|let|var)\s+(?P<variable>{_ID})\s*:)"
    r"\s*\((?P<params>[^()]*)\)\s*(?::|=>)\s*(?P<result>[^;\n]+)", re.M)
_DTS_DEFAULT = re.compile(rf"(?:^|(?<=;))[ \t]*export(?:\s+default\s+|\s*=\s*)({_ID})[ \t]*(?:;|$)", re.M)


def _top_level_declarations(source: str) -> tuple[str, dict[str, set[str]]]:
    aliases: dict[str, set[str]] = {}
    pieces = []
    depth = start = 0
    for token in _DTS_TOKEN.finditer(source):
        value = token.group()
        if not depth:
            pieces.append(source[start:token.start()])
            if token["exports"]:
                # Local aliases refer to declarations in this same file. Do
                # not follow re-exports into other modules.
                for binding in value[value.index("{") + 1:-1].split(","):
                    alias = re.fullmatch(rf"({_ID})(?:\s+as\s+({_ID}))?", binding.strip())
                    if alias:
                        aliases.setdefault(alias[1], set()).add(alias[2] or alias[1])
            pieces.append(" " if value.startswith("/") else "{}")
        if value == "{":
            depth += 1
        elif value == "}" and depth:
            depth -= 1
        start = token.end()
    if not depth:
        pieces.append(source[start:])
    return "".join(pieces), aliases


def _preview_callables(raw: str):
    cleaned, aliases = _top_level_declarations(raw)
    for name in _DTS_DEFAULT.findall(cleaned):
        aliases.setdefault(name, set()).add("default")
    for match in _DTS_CALLABLE.finditer(cleaned):
        name = match["name"] or match["variable"]
        names = set(aliases.get(name, ()))
        if match["export"] and (match["default"] or name):
            names.add("default" if match["default"] else name)
        for public in sorted(names):
            yield public, match["params"], match["result"]


def _preview_result(raw: str) -> Type | None:
    # Promise assimilation applies to the call result, never to its arguments
    # or to Promise objects nested inside arrays and maps.
    promise = re.fullmatch(r"Promise\s*<(.+)>", raw.strip())
    result = promise.group(1).strip() if promise else raw.strip()
    if result in ("Uint8Array", "Buffer"):
        return Type("List", (INT,))
    if result in ("Float32Array", "Float64Array"):
        return Type("List", (FLOAT,))
    return _parse_ts_type(result)


def discover_dts(module: str, search_dir: Path | None = None) -> tuple[dict[str, Signature], str | None]:
    """Statically parse exported functions without evaluating a dependency."""
    preview = ALLOW_PACKAGE_SUBPATHS
    if preview:
        selected = preview_declaration(module, search_dir)
        dts = selected[1] if selected else None
    elif module == POSIX or _PACKAGE.fullmatch(module):
        dts = _locate_dts_file(module, search_dir)
    else:
        dts = None
    if dts is None:
        return {}, None
    try:
        raw = dts.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return {}, None
    if preview:
        declarations = _preview_callables(raw)
    else:
        cleaned = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
        cleaned = re.sub(r"//[^\n]*", "", cleaned)
        declarations = (match.groups() for match in _DTS_FN.finditer(cleaned))
    found: dict[str, Signature] = {}
    seen = set()
    for name, raw_params, raw_ret in declarations:
        if name.startswith("_") or (not preview and name in found):
            continue
        if preview:
            if name in seen:
                found.pop(name, None)  # No unsound first-match overloads.
                continue
            seen.add(name)
        raw_params = raw_params.strip()
        ret_t = _preview_result(raw_ret) if preview else _parse_ts_type(raw_ret)
        if ret_t is None or ret_t == NONE:
            continue
        params: list[Type] = []
        min_arity = 0
        ok = True
        if raw_params:
            for item in _split_top_level(raw_params, ","):
                if not item or item.startswith("..."):
                    ok = False
                    break
                if ":" not in item:
                    ok = False
                    break
                pname, ptype_str = item.split(":", 1)
                pname = pname.strip()
                optional = pname.endswith("?")
                # A TypeScript receiver is not a positional argument.
                if preview and (pname == "this" or not re.fullmatch(rf"{_ID}\??", pname)):
                    ok = False
                    break
                pt = _parse_ts_type(ptype_str)
                if pt is None or pt == NONE:
                    ok = False
                    break
                params.append(pt)
                if not optional and min_arity == len(params) - 1:
                    min_arity += 1
        if ok:
            found[name] = Signature(tuple(params), ret_t, min_arity=min_arity)
    return found, str(dts)


def package_root(name: str, *, allow_subpaths: bool = False) -> str | None:
    if _PACKAGE.fullmatch(name):
        return name
    if not allow_subpaths or len(name) > 512:
        return None
    parts = name.split("/")
    width = 2 if name.startswith("@") else 1
    root = "/".join(parts[:width])
    inner = parts[width:]
    if not _PACKAGE.fullmatch(root) or not inner:
        return None
    if not all(len(part) <= 128 and re.fullmatch(r"[A-Za-z0-9_](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?", part)
               and part.casefold() != "node_modules" for part in inner):
        return None
    return root


def check_target(name: str):
    if name != POSIX and package_root(name, allow_subpaths=ALLOW_PACKAGE_SUBPATHS) is None:
        expected = "an npm package or package subpath" if ALLOW_PACKAGE_SUBPATHS else "a bare npm package name"
        raise BError("E_IMPORT", f"Expected {POSIX} or {expected}, got {name!r}")


def check_declaration(module, member, signature):
    if module == POSIX or len(member) != 1 or member[0].startswith("_"):
        raise BError("E_FOREIGN", "Declare a public, directly named export of an npm package")

    def supported(typ):
        return (typ.name in ("Bool", "Text", "Int", "Float")
                or typ.name in ("Option", "List", "Dict") and all(supported(t) for t in typ.args))

    if not all(supported(t) for t in (*signature.params, signature.result)):
        raise BError("E_FOREIGN", "Node declarations require concrete JSON value types")


def provenance(module):
    return {"semver": "curated-semver-7", "fastest-levenshtein": "curated-fastest-levenshtein-1"}.get(
        module, "curated-node-api")


def describe(module):
    check_target(module)
    sigs = dict(CATALOG.get(module, {}))
    prov = provenance(module) if module in CATALOG else "declaration-required"
    origin = "static B catalog"
    dts_sigs, dts_path = discover_dts(module)
    if dts_sigs:
        for k, v in dts_sigs.items():
            sigs.setdefault(k, v)
        if module not in CATALOG:
            prov = "dts-auto-discovery"
            origin = dts_path or "node_modules .d.ts"
    return {
        "target": "js:" + module, "origin": origin,
        "provenance": prov,
        "installed_version_checked": False, "behavior_proven": False,
        "signatures": [
            {"name": name, "parameters": [str(t) for t in sig.params], "result": str(sig.result),
             "min_arity": sig.required}
            for name, sig in sorted(sigs.items())
        ],
    }
