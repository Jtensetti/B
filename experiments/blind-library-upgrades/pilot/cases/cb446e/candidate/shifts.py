def slot(minute: int) -> int:
    """Return zero-based half-hour slot for a minute from 0 to 1439 inclusive."""
    return divmod(minute, 30)[0]
