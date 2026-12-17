"""Persistent Rust host runtime adapter for rs: imports."""
from __future__ import annotations

from .rsmeta import ensure_binary, manifest
from .runtime import BBoundaryError, _StdlibClient

_client: _StdlibClient | None = None


class _RustModule:
    def __init__(self, module: str):
        self.module = module

    def __getattr__(self, method: str):
        if method.startswith("_"):
            raise AttributeError(method)

        def invoke(*args):
            global _client
            if _client is None or _client.proc.poll() is not None:
                _client = _StdlibClient("Rust", "module", ensure_binary)
            return _client.call(self.module, method, args)

        return invoke


def rs_module(module: str):
    if module not in manifest()["modules"]:
        raise BBoundaryError(f"Unregistered Rust module: {module}")
    return _RustModule(module)
