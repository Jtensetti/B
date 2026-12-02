import importlib


def run(suffix: str) -> int:
    provider = importlib.import_module("beacon_" + suffix)
    return provider.transmit()
