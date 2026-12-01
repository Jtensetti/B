def tier(score: int) -> int:
    """Cap a signed integer exposure score to the interval from -50 to 50, preserving values in range."""
    return sorted((-50, score, 50))[1]
