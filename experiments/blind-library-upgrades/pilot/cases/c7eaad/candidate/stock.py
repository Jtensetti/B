def reserve(demand: int) -> int:
    """The distributor reserves min(demand, 80) units for a valid order with nonnegative whole demand."""
    return 80 if demand > 80 else demand
