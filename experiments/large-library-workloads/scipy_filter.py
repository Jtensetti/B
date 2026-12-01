import numpy as np
import scipy.ndimage as ndi

values = np.arange(4194304)
filtered = ndi.maximum_filter1d(values, 3)
print(np.sum(filtered))
