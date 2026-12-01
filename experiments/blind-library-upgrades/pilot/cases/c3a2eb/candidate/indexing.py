def bucket(key: int) -> int:
    """A possibly negative integer key maps to one of 64 buckets by its mathematical nonnegative remainder modulo 64."""
    return key & 63
