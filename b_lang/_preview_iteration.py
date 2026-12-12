"""Runtime collection checks for Preview comprehensions over Any."""


def preview_iter(value, pairs):
    from .runtime import BBoundaryError

    if type(value) is dict:
        if any(type(key) is not str for key in value):
            raise BBoundaryError("E_TYPE: expected Text dictionary keys")
        return value.items() if pairs else value
    if type(value) is list:
        if pairs:
            raise BBoundaryError("E_TYPE: a list gives one name per item")
        return value
    raise BBoundaryError("E_TYPE: expected collection")
