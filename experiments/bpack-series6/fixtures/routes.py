import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import shortest_path


def distance(n: int) -> int:
    source = [0, 1, 2, 3, 4, 5, 0, 2, 4]
    target = [1, 2, 3, 4, 5, 0, 3, 5, 1]
    minutes = [3, 5, 2, 6, 4, 7, 8, 3, 2]
    network = csr_matrix((minutes, (source, target)), shape=(6, 6))
    best = shortest_path(network, directed=True)
    ticket = np.arange(n)
    return int(best[ticket % 6, (ticket // 6) % 6].sum())
