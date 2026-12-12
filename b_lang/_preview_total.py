"""The Preview total operation must agree across Python hosts and exports."""
from math import isfinite


def preview_total(values):
    # The integer prefix remains exact until the first selected Float. Start
    # compensating there, using the same operations as the native engine.
    high = 0
    low = 0.0
    for value in values:
        if type(high) is int:
            if type(value) is int:
                high += value
                continue
            high = float(high)
        x = float(value)
        next_high = high + x
        if abs(high) >= abs(x):
            low += (high - next_high) + x
        else:
            low += (x - next_high) + high
        high = next_high
    if low and isfinite(low):
        return high + low
    return high
