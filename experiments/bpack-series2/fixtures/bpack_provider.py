import importlib


def run() -> int:
    plugin = importlib.import_module("bpack_" + "plugin")
    return plugin.run()
