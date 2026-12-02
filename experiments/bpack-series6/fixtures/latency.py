import numpy as np
import pandas as pd


def in_band(n: int) -> int:
    delay = pd.Series((19 * np.arange(n) + 3) % 211)
    groups = pd.cut(delay, [-1, 33, 71, 129, 210],
                    labels=["fast", "regular", "busy", "late"])
    return int(groups.value_counts(sort=False)["regular"])
