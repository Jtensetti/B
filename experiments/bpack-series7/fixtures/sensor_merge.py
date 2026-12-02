import numpy as np


def total(n: int) -> int:
    index = np.arange(n, dtype=np.int64)
    readings = np.stack(((7 * index + 4) % 31, (5 * index + 9) % 29, (3 * index + 8) % 23))
    return int(np.median(readings, axis=0).sum())
