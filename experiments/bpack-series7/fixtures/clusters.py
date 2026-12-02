import numpy as np
from scipy.ndimage import label


def count(n: int) -> int:
    i = np.arange(n, dtype=np.int64)
    active = ((i % 43 >= 6) & (i % 43 < 17)) | (i % 13 < 2)
    _, events = label(active)
    return int(events)
