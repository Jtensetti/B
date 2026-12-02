import numpy as np
import pandas as pd


def total(n: int) -> int:
    i = np.arange(n, dtype=np.int64)
    values = pd.Series((13 * i + 1) % 97)
    missing = np.isin(i % 11, [0, 1, 6])
    return int(values.mask(missing).ffill().fillna(0).sum())
