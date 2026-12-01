"""Freeze caller-selected, deterministic dependency calls and replay them before application startup."""
import inspect
import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path

from b_lang.compiler import compile_b
from b_lang.lowering import PythonLowerer, _python_name
from b_lang.types import BError


def sidecar(file):
    return file.with_suffix(file.suffix + ".api-lock.json")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def write_lock(path, lock):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(lock, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _calls(e):
    if e is None:
        return
    if e.op == "call" and e.foreign_path:
        yield e.foreign_path
    for child in e.operands:
        yield from _calls(child)


def _interface(symbol):
    return {k: v for k, v in symbol.to_dict().items() if k in ("signatures", "semantics")}


def _preserves_interface(current, locked):
    if current == locked:
        return True
    signatures = current["signatures"]
    previous = locked.get("signatures")
    if not isinstance(previous, list) or len(previous) != 1 or len(signatures) != 1:
        return False  # A changed overload set may select a different implementation.
    if {**locked, "signatures": signatures} != current:
        return False  # Units, currency and other semantic facets must still agree.
    old, new = previous[0], signatures[0]
    return (isinstance(old, dict) and old.keys() == new.keys() and old["result"] == new["result"]
            and isinstance(old["parameters"], list) and type(old["required"]) is int
            and new["required"] <= old["required"] <= len(old["parameters"])
            and new["parameters"][:len(old["parameters"])] == old["parameters"])


def _check_shape(cases, verifying):
    if not isinstance(cases, dict) or not cases:
        raise BError("E_API_CONTRACT", "Specify at least one used dependency operation")
    for path, entry in cases.items():
        if verifying:
            if not isinstance(entry, dict) or not isinstance(entry.get("interface"), dict):
                raise BError("E_API_CONTRACT", f"{path}: missing locked interface")
            rows = entry.get("calls")
        else:
            rows = entry
        if not isinstance(rows, list) or not rows:
            raise BError("E_API_CONTRACT", f"{path}: expected at least one input")
        for row in rows:
            if verifying and (not isinstance(row, dict) or "output" not in row):
                raise BError("E_API_CONTRACT", f"{path}: invalid locked call")
            args = row.get("args") if verifying else row
            if not isinstance(args, list):
                raise BError("E_API_CONTRACT", f"{path}: every input must be an array")


def qualify(file, config, *, verify=False):
    if verify:
        if not isinstance(config, dict) or (config.get("schema"), config.get("version")) != ("b-api-lock", 1):
            raise BError("E_API_CONTRACT", "Unsupported API lock")
        config = config.get("operations")
    _check_shape(config, verify)
    options = {"base_dir": file.resolve().parent} if "base_dir" in inspect.signature(compile_b).parameters else {}
    ir = compile_b(file.read_text(encoding="utf-8"), **options).ir
    used = {p for s in ir.statements for e in (s.expr, s.requires, s.ensures) for p in _calls(e)}
    symbols = {s.path: s for s in ir.foreign_symbols}
    imports = [s for s in ir.statements if s.op == "import"]
    bindings = {}
    for path in config:
        if path not in used or path not in symbols:
            raise BError("E_API_SIGNATURE", f"{path}: missing from the program's checked library calls")
        if verify and not _preserves_interface(_interface(symbols[path]), config[path]["interface"]):
            raise BError("E_API_SIGNATURE", f"{path}: the declared interface has changed")
        choices = [(s, f"{s.backend}:{s.target}.") for s in imports if path.startswith(f"{s.backend}:{s.target}.")]
        if not choices:
            raise BError("E_API_CONTRACT", f"{path}: requires a module-level operation")
        stmt, prefix = max(choices, key=lambda pair: len(pair[1]))
        bindings[path] = (stmt.name, path[len(prefix):].split("."))
    selected = {alias for alias, _ in bindings.values()}
    setup = replace(ir, statements=tuple(s for s in imports if s.name in selected))
    ns = {"__name__": "__b_dependency_check__", "__file__": str(file.resolve())}
    results = {}
    try:
        exec(compile(PythonLowerer().lower(setup), "<B dependency imports>", "exec"), ns)
        for path, spec in config.items():
            alias, members = bindings[path]
            fn = ns[_python_name(alias)]
            for member in members:
                fn = getattr(fn, member)
            calls = []
            seen = set()
            for row in spec["calls"] if verify else spec:
                args = row["args"] if verify else row
                key = canonical(args)
                if key in seen:
                    raise BError("E_API_CONTRACT", f"{path}: duplicate input {key}")
                seen.add(key)
                # Copy at the boundary: a library may mutate the arguments it receives.
                def observe():
                    return canonical(fn(*json.loads(key)))
                try:
                    actual = observe()
                    expected = canonical(row["output"]) if verify else observe()
                except BError:
                    raise
                except (RuntimeError, TypeError, ValueError, OSError, ArithmeticError, LookupError) as exc:
                    raise BError("E_API_OBSERVATION", f"{path} on {key}: {exc}") from exc
                if actual != expected:
                    code = "E_API_BEHAVIOR" if verify else "E_API_UNSTABLE"
                    raise BError(code, f"{path} on {key}: expected {expected}, observed {actual}")
                calls.append({"args": args, "output": json.loads(actual)})
            results[path] = {"interface": _interface(symbols[path]), "calls": calls}
    finally:
        if "_b_js_session" in ns:
            ns["_b_js_session"].close()
    return {"schema": "b-api-lock", "version": 1, "operations": results,
            "coverage": {"used": len(used), "qualified": len(results),
                         "without_examples": sorted(used - results.keys())}}


def for_edition(file, config, edition, *, verify=False):
    from . import editions
    marked = editions.declared(file, edition)
    edition = marked or editions.DEFAULT_EDITION
    if not verify and isinstance(config, dict):
        config = {path: expand_inputs(path, rows) for path, rows in config.items()}
    if verify and (not isinstance(config, dict) or config.get("edition") != edition):
        raise BError("E_API_CONTRACT", f"Expected a dependency lock for source edition {edition}")
    if marked is None:
        report = qualify(file, config, verify=verify)
    else:
        with tempfile.TemporaryDirectory(prefix="b-api-input-") as folder:
            inputs = Path(folder) / "cases.json"
            inputs.write_text(canonical(config), encoding="utf-8")
            action = "verified-calls" if verify else "qualified-calls"
            result = editions.invoke(file, edition, action, [str(inputs)], capture=True)
        if result.returncode:
            raise BError("E_API_CONTRACT", f"Dependency check failed in the {edition} reader")
        report = json.loads(result.stdout)
    return {**report, "edition": edition}


def expand_inputs(path, rows):
    """Translate a client's inclusive single-argument domain into ordinary v1 examples."""
    if not isinstance(rows, dict):
        return rows
    bounds = rows.get("int_range")
    if (set(rows) != {"int_range"} or not isinstance(bounds, list) or len(bounds) != 2
            or any(type(n) is not int for n in bounds)):
        raise BError("E_API_CONTRACT", f"{path}: int_range expects two inclusive integer bounds")
    low, high = bounds
    if not 1 <= high - low + 1 <= 10000:
        raise BError("E_API_CONTRACT", f"{path}: int_range must contain between 1 and 10000 values")
    return [[n] for n in range(low, high + 1)]
