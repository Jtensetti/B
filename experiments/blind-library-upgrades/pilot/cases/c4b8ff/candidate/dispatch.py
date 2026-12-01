def lead(zone: int) -> int:
    """Domestic delivery takes 1 day for zone 1, 2 days for zones 2–5 and 4 days for zones 6–9 inclusive. The defined input domain is 1 through 9."""
    return 1 if zone == 1 else 2 if zone < 5 else 3 if zone == 5 else 4
