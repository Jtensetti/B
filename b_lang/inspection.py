"""Describe compiler-visible Python bindings and local library projects for b inspect."""
import os
import sys
from pathlib import Path

from .discovery import inspect_python
from .interop import ForeignCatalog
from .types import BError, BINDINGS, Overloads


def _signature(name, sig):
    return {"name": name, "parameters": [str(t) for t in sig.params],
            "result": str(sig.result), "min_arity": sig.required}


def python_report(module):
    # The installed console script starts in its bin directory. Match the module
    # search of a .bee file next to the library without importing the library.
    sys.path.insert(0, str(Path.cwd()))
    try:
        found = inspect_python(module)
    finally:
        sys.path.pop(0)
    if found.source_kind == "unavailable":
        raise BError("E_IMPORT", f"Python module {module} is not installed")
    catalog = ForeignCatalog()
    catalog.add_python_module(module, found)
    target = f"py:{module}"
    paths = set(catalog.symbols)
    paths.update(key for key in BINDINGS if key.rpartition(".")[0] == target)
    rows = []
    for path in sorted(paths):
        symbol = catalog.lookup(path)
        name = path.removeprefix(target + ".")
        variants = symbol.binding.options if isinstance(symbol.binding, Overloads) else (symbol.binding,)
        for i, variant in enumerate(variants, start=1):
            rows.append(dict(_signature(name, variant), overload=len(variants) > 1, variant=i,
                             provenance=symbol.provenance))
    skipped = {name: why for name, why in found.skipped.items() if f"{target}.{name}" not in paths}
    return {"target": target, "origin": found.source, "provenance": found.source_kind,
            "signatures": rows, "skipped": skipped, "behavior_proven": False}


def project_report(backend, path):
    from . import goadapter, rustadapter, csadapter

    adapter = {"go": goadapter, "rust": rustadapter, "cs": csadapter}[backend]
    functions = adapter.describe(path)
    origin = (Path(os.environ.get("B_PROGRAM_DIR") or Path.cwd()) / path).resolve()
    rows = [_signature(name, function.signature) for name, function in sorted(functions.items())]
    return {"target": f"{backend}:{path}", "origin": str(origin),
            "provenance": f"{backend}-metadata", "signatures": rows, "behavior_proven": False}
