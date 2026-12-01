def cents(units: int, price: int = 125) -> int:
    """Convert nonnegative quantities to invoice cents at 125 cents per unit."""
    return price * units
