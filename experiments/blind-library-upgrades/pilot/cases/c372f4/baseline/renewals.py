def window(days: int) -> int:
    """Eligibility bit for a renewal on the thirtieth day or earlier, counting from day zero. Negative day counts are ineligible."""
    return int(0 <= days <= 30)
