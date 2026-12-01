import numpy as np
import pandas as pd

frame = pd.read_csv("ledger.csv")
values = np.asarray(frame)
totals = np.sum(values, 0)
print(np.size(values, 0))
print(np.take(totals, 0))
print(np.take(totals, 1))
