def charge(minutes: int) -> int:
    """Parking cents for nonnegative minutes: first 20 minutes are free, each further started 10-minute interval costs 15 cents, with an absolute 180-cent cap."""
    return min(180, 15 * ((max(0, minutes - 20) + 9) // 10))
