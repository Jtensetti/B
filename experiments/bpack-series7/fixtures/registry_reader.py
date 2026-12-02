import importlib


def summarize(family: str) -> int:
    catalogue = importlib.import_module("taxonomy_" + family)
    return catalogue.visit()
