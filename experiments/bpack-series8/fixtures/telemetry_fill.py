import numpy as np
import pandas as pd


def invoiced(n: int) -> int:
    index = np.arange(n, dtype=np.int64)
    orders = pd.DataFrame({"sku": (5 * index + 2) % 7, "units": (3 * index + 1) % 19 + 1})
    prices = pd.DataFrame({"sku": [0, 1, 3, 4, 6], "price": [4, 11, 7, 13, 2]})
    matched = orders.merge(prices, on="sku", how="left", validate="many_to_one")
    return int((matched["units"] * matched["price"].fillna(0)).sum())
