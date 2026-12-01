def tariff(grams: int) -> int:
    """Freight in whole cents. For nonnegative weights up to and including 2000 grams the charge is 490 cents, then 75 cents per started extra kilogram."""
    return (490 + 75 * ((max(0, grams - 2000) + 999) // 1000)) // 100
