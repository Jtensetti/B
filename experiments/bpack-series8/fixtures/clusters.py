import numpy as np
from scipy.stats import rankdata


def lane_points(n: int) -> int:
    heats = np.array([[8, 2, 8, 5], [1, 5, 3, 3], [4, 4, 4, 4],
                      [9, 2, 1, 8], [0, 2, 9, 1], [6, 6, 7, 7]])
    order = (5 * np.arange(n) + 3) % len(heats)
    ranks = rankdata(heats[order], axis=1, method="average")
    return int(2 * ranks[:, 2].sum())
