def cents(units: int) -> int:
    """Convert nonnegative quantities to invoice cents at 125 cents per unit."""
    return 125 * units
