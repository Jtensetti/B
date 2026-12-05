"""Call native Python coroutine functions from a synchronous Bee program."""
import importlib
import inspect
from types import ModuleType

from .runtime import BBoundaryError


class _AsyncPythonModule:
    def __init__(self, module: ModuleType):
        self._module = module

    def __getattr__(self, name):
        member = getattr(self._module, name)
        if isinstance(member, ModuleType):
            return _AsyncPythonModule(member)
        if not inspect.iscoroutinefunction(member):
            return member

        def call(*args, **kwargs):
            import asyncio

            try:
                asyncio.get_running_loop()
            except RuntimeError:
                pass
            else:
                raise BBoundaryError("Bee cannot await a Python function inside an already running event loop")
            return asyncio.run(member(*args, **kwargs))

        return call


def import_async_module(path: str):
    return _AsyncPythonModule(importlib.import_module(path))
