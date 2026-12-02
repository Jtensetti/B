import numpy as np
import pandas as pd


def charge(n: int) -> int:
    index = np.arange(n, dtype=np.int64)
    readings = pd.DataFrame({"lane": index % 83, "items": (3 * index + 1) % 19})
    tariff = pd.DataFrame({"lane": [2, 17, 50], "cents": [9, 5, 3]})
    billed = readings.merge(tariff, on="lane", how="inner")
    return int((billed["items"] * billed["cents"]).sum())
