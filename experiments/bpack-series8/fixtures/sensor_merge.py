import numpy as np


def total_fee(n: int) -> int:
    address = (37 * np.arange(n, dtype=np.int64) + 19) % 401
    starts = np.array([0, 60, 130, 220, 350])
    charges = np.array([3, 7, 5, 11, 2])
    owners = starts.searchsorted(address, side="right") - 1
    return int(charges[owners].sum())
