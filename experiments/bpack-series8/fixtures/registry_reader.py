import importlib


def summarize(family: str) -> int:
    classifier = importlib.import_module("taxonomy_" + family)
    return classifier.classify()
