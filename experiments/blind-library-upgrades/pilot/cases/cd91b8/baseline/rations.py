def crates(items: int) -> int:
    """Pack nonnegative whole items in crates of twelve. Count the number of crates needed, including a partially filled last crate."""
    return (items + 11) // 12
