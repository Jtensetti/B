from importlib import import_module


def evaluate(prefix: str, suffix: str) -> int:
    plugin = import_module("_".join((prefix, suffix)))
    return plugin.invoice()
