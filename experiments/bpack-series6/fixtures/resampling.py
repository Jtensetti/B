import numpy as np


def above(n: int) -> int:
    phase = np.arange(n) % 64
    voltage = np.interp(phase, [0, 16, 32, 48, 63], [0, 32, 0, -16, 14])
    return int(np.count_nonzero(voltage >= 9))
