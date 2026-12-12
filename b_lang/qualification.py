"""Freeze caller-selected, deterministic dependency calls and replay them before application startup."""
import inspect
import json
import os
import sys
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


def _mentions(message, path):
    import re
    return re.search(r"(?<![\w.:/])" + re.escape(path) + r"(?![\w./])", message) is not None


CALL_SECONDS = 30


def _observe(fn, path, key):
    """('output', canonical JSON) or ('error', kind, exception) for one call on a fresh copy of the input.

    An error the library raises or returns is part of its recorded behavior. Its kind, not its
    message, is compared: the Python or Java exception class, or ForeignError/NodeError for other hosts.
    A boundary failure, such as a result of the wrong type, is not."""
    import threading
    # Frozen readers run this file outside its package and may predate NodeError.
    from b_lang.runtime import BBoundaryError
    done = {}

    def call():
        jpype = sys.modules.get("jpype")
        jvm_was_running = jpype is not None and jpype.isJVMStarted()
        try:
            done["value"] = ("output", canonical(fn(*json.loads(key))))
        except BaseException as exc:  # noqa: BLE001 - classified below
            done["error"] = exc
        finally:
            # JNI treats the thread that starts a JVM as a non-daemon thread.
            # A qualification worker is short-lived; detach it before shutdown.
            jpype = sys.modules.get("jpype")
            if not jvm_was_running and jpype is not None and jpype.isJVMStarted():
                jpype.java.lang.Thread.detach()

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    worker.join(CALL_SECONDS)
    if worker.is_alive():
        raise _Timeout("E_API_OBSERVATION", f"{path} on {key}: did not return within {CALL_SECONDS} s")
    if "value" in done:
        return done["value"]
    exc = done["error"]
    # Method.invoke wraps every provider failure in the same Java exception.
    # Record the class thrown by the method, preserving any nested cause.
    if type(exc).__name__ == "java.lang.reflect.InvocationTargetException":
        jpype = sys.modules.get("jpype")
        if jpype is not None and isinstance(exc, jpype.JException):
            target = exc.getTargetException()
            if target is not None:
                exc = target
    if isinstance(exc, BError):
        raise exc
    if isinstance(exc, BBoundaryError) and str(exc).startswith("Node: Missing named export"):
        raise BError("E_API_SIGNATURE", f"{path}: the library no longer exports it") from exc
    if type(exc).__name__ == "ForeignError":
        return "error", "ForeignError", exc
    if isinstance(exc, BBoundaryError) and str(exc).startswith("Node: "):
        return "error", "NodeError", exc
    if not isinstance(exc, (BBoundaryError, KeyboardInterrupt, SystemExit)):
        return "error", type(exc).__name__, exc
    raise BError("E_API_OBSERVATION", f"{path} on {key}: {exc}") from exc


class _Timeout(BError):
    pass


def _show(outcome):
    return f"error {outcome[1]}" if outcome[0] == "error" else outcome[1]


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
            if verifying and (not isinstance(row, dict) or ("output" in row) == ("error" in row)
                              or not isinstance(row.get("error", ""), str)):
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
    try:
        ir = compile_b(file.read_text(encoding="utf-8"), **options).ir
    except BError as exc:
        # With a lock, a changed library interface is reported against the locked operation.
        changed = [path for path in config if verify and exc.code in ("E_FOREIGN", "E_ARITY", "E_TYPE")
                   and _mentions(exc.message, path)]
        if changed:
            raise BError("E_API_SIGNATURE", f"{changed[0]}: the library interface changed: {exc}") from exc
        raise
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
                try:
                    fn = getattr(fn, member)
                except AttributeError as exc:
                    raise BError("E_API_SIGNATURE", f"{path}: the library no longer defines {member}") from exc
            calls = []
            seen = set()
            for row in spec["calls"] if verify else spec:
                args = row["args"] if verify else row
                key = canonical(args)
                if key in seen:
                    raise BError("E_API_CONTRACT", f"{path}: duplicate input {key}")
                seen.add(key)
                actual = _observe(fn, path, key)
                if verify:
                    expected = ("error", row["error"]) if "error" in row else ("output", canonical(row["output"]))
                else:
                    expected = _observe(fn, path, key)
                    if expected[:2] != actual[:2]:
                        raise BError("E_API_UNSTABLE", f"{path} on {key}: expected {_show(expected)}, "
                                                       f"observed {_show(actual)}")
                if actual[:2] != expected[:2]:
                    if expected[0] == "output" and actual[0] == "error":
                        raise BError("E_API_OBSERVATION", f"{path} on {key}: {actual[2]}")
                    raise BError("E_API_BEHAVIOR", f"{path} on {key}: expected {_show(expected)}, "
                                                   f"observed {_show(actual)}")
                calls.append({"args": args, "output": json.loads(actual[1])} if actual[0] == "output"
                             else {"args": args, "error": actual[1]})
            results[path] = {"interface": _interface(symbols[path]), "calls": calls}
    except _Timeout:
        ns.pop("_b_js_session", None)  # a call is still running; the process exits without waiting for it
        raise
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
            # Provider stdout belongs to the provider. Keep the report and the
            # original typed diagnostic on a separate channel for the caller.
            output = inputs.with_name("report.json")
            result = editions.invoke(file, edition, action, [str(inputs), str(output)], capture=True)
            if result.returncode:
                try:
                    diagnostic = json.loads(output.read_bytes())
                except (OSError, ValueError):
                    diagnostic = None
                if isinstance(diagnostic, dict) and isinstance(diagnostic.get("code"), str) and isinstance(diagnostic.get("message"), str):
                    raise BError(diagnostic["code"], diagnostic["message"])
                raise BError("E_API_CONTRACT", f"Dependency check failed in the {edition} reader")
            report = json.loads(output.read_bytes())
    return {**report, "edition": edition}


def expand_inputs(path, rows):
    """Translate a client's declared input domain into ordinary v1 examples.

    {"int_range": [low, high]} is every integer from low to high for a one-argument operation.
    {"grid": [values for argument 1, values for argument 2, ...]} is every combination."""
    if not isinstance(rows, dict):
        return rows
    if set(rows) == {"grid"}:
        axes = rows["grid"]
        if (not isinstance(axes, list) or not axes or any(not isinstance(a, list) or not a for a in axes)):
            raise BError("E_API_CONTRACT", f"{path}: grid expects one non-empty list of values per argument")
        import itertools
        import math
        if math.prod(len(a) for a in axes) > 10000:
            raise BError("E_API_CONTRACT", f"{path}: grid must contain at most 10000 combinations")
        return [list(c) for c in itertools.product(*axes)]
    bounds = rows.get("int_range")
    if (set(rows) != {"int_range"} or not isinstance(bounds, list) or len(bounds) != 2
            or any(type(n) is not int for n in bounds)):
        raise BError("E_API_CONTRACT", f"{path}: expected an int_range with two inclusive integer bounds or a grid")
    low, high = bounds
    if not 1 <= high - low + 1 <= 10000:
        raise BError("E_API_CONTRACT", f"{path}: int_range must contain between 1 and 10000 values")
    return [[n] for n in range(low, high + 1)]
