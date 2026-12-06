"""Call a native Python coroutine from a synchronous Bee program."""

import inspect


def py_preview_call(function, *args, **kwargs):
    if not inspect.iscoroutinefunction(function):
        return function(*args, **kwargs)

    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        from .runtime import BBoundaryError

        raise BBoundaryError("Bee cannot await a Python function inside an already running event loop")
    return asyncio.run(function(*args, **kwargs))
