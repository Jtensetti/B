def premium(minutes: int) -> int:
    """Premium cents paid per completed quarter hour of overtime. Pay seven cents per completed block of fifteen nonnegative minutes."""
    return 7 * ((minutes + 14) // 15)
