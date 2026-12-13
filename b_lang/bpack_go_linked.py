"""Generate a closed function table for Preview's opt-in Go-linked runner."""

import json
import re
from pathlib import Path

from . import goadapter
from .bpack_host_build import _GO_VALUE_PACKAGES, _go_snapshot_members
from .types import BError

# Only value-oriented packages from the installed standard library.
# net/url's text operations do not perform requests or resolve hostnames.
_URL_OPERATIONS = {"JoinPath", "PathEscape", "PathUnescape", "QueryEscape", "QueryUnescape"}


def _supported(wire: str) -> bool:
    while wire.startswith("[]"):
        wire = wire[2:]
    return wire in goadapter._INTS or wire in ("bool", "string")


def _deny(reason):
    raise BError("E_GO_LINKED", f"{reason}. Use --go-native for a separate Go worker")


def _table(ir, routes):
    symbols = ir.get("foreign_symbols", [])
    calls = {s["path"]: s for s in symbols}
    if not calls or len(calls) != len(symbols):
        _deny("Expected distinct typed Go symbols")
    selected = _go_snapshot_members(ir, set(calls))
    packages = {s["target"] for s in ir["statements"] if s["op"] == "import"}
    if set(selected) != packages or not packages <= _GO_VALUE_PACKAGES | {"net/url"}:
        _deny("Linked calls require direct imports from supported Go standard packages")
    used = sorted(path for path in packages if selected[path])
    if not used or routes != {"go:" + path: "go-linked" for path in used}:
        _deny("Go routes disagree with selected packages")
    # Imports come from the closed package set. Identifiers are checked
    # against the actual Go reader. Do not copy expressions from BIR to Go.
    quote = json.dumps
    source = ["//go:build bee_go_host", "", "package main", "", "import ("]
    source.extend(f"\tlib{i} {quote(path)}" for i, path in enumerate(used))
    source.extend([")", "", "const linkedGoOnly = true", "", "var linkedGoRoutes = map[string]goLinkedEntry{"])
    count = 0
    for i, path in enumerate(used):
        available = goadapter.describe(path)
        for name in sorted(selected[path]):
            key = f"go:{path}.{name}"
            item, fn = calls.get(key), available.get(name)
            method = name.rsplit(".", 1)[-1]
            if (
                not fn
                or not item
                or item.get("provenance") != "go-metadata"
                or not re.fullmatch(r"(?:outputs\.|nullable\.)?[A-Z][A-Za-z0-9_]*", name)
            ):
                _deny(f"Cannot link the Go symbol {key}")
            if path == "net/url" and method not in _URL_OPERATIONS:
                _deny(f"Unsupported URL operation {key}")
            if not all(_supported(w) for w in fn.params + fn.results):
                _deny(f"Unsupported linked types in {key}")
            params = [str(t) for t in fn.signature.params]
            result = str(fn.signature.result)
            signature = {"parameters": params, "result": result, "required": len(params)}
            if item.get("signatures") != [signature]:
                _deny(f"Signature drift for {key}")
            inputs = ", ".join(map(quote, params))
            copies = ", ".join(map(str, fn.outputs))
            record = "true" if fn.signature.result.name == "Record" else "false"
            source.append(
                f"\t{quote(key)}: {{fn: lib{i}.{method}, params: []string{{{inputs}}}, "
                f"result: {quote(result)}, outputs: []int{{{copies}}}, record: {record}}},"
            )
            count += 1
    if count != len(calls):
        _deny("Incomplete Go link table")
    return "\n".join([*source, "}", ""])


def overlay(root: Path, src: Path, ir, hosts: Path) -> Path:
    """Replace the empty table for one build without changing the installed VM."""
    table = _table(ir, json.loads(hosts.read_bytes()))
    generated = root / "go_routes.go"
    generated.write_text(table, encoding="utf-8")
    option = root / "overlay.json"
    option.write_text(json.dumps({"Replace": {str(src / generated.name): str(generated)}}), encoding="utf-8")
    return option
