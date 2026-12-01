import numpy as np

values = np.arange(4194304)
residues = np.remainder(values, 1024)
print(np.dot(residues, residues))
