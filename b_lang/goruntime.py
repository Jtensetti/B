"""Persistent Go host runtime adapter for go: imports."""
from __future__ import annotations

from .gometa import ensure_binary, manifest
from .runtime import BBoundaryError, _StdlibClient

_client: _StdlibClient | None = None


class _GoPackage:
    def __init__(self, package: str):
        self.package = package

    def __getattr__(self, method: str):
        if method.startswith("_"):
            raise AttributeError(method)

        if not any(row["name"] == method for row in manifest()["packages"][self.package]):
            from .goadapter import go_module as load
            return getattr(load(self.package), method)

        def invoke(*args):
            global _client
            if _client is None or _client.proc.poll() is not None:
                _client = _StdlibClient("Go", "package", ensure_binary)
            return _client.call(self.package, method, args)

        return invoke


def go_module(package: str):
    if package not in manifest()["packages"]:
        raise BBoundaryError(f"Unregistered Go package: {package}")
    return _GoPackage(package)
