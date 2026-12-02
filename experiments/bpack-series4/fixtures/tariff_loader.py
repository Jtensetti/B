import importlib


def charge(service: str) -> int:
    provider = importlib.import_module("tariff_" + service)
    return provider.settle()
