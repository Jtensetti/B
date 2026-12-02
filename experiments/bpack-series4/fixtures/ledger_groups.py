import numpy as np
import pandas as pd


def exposure(n: int) -> int:
    seq = np.arange(n, dtype=np.int64)
    payments = pd.DataFrame({"team": seq % 53, "weight": 1 + seq % 11})
    grouped = payments.groupby("team", sort=False)["weight"].sum()
    return int(grouped.loc[7] + 3 * grouped.loc[19])
