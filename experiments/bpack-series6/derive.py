"""Derive the registered answers without compiling or importing any study client."""

import itertools
import json
import math


def cyclic(n, term, period):
    cycles, tail = divmod(n, period)
    return cycles * sum(term(i) for i in range(period)) + sum(term(i) for i in range(tail))


def covered_points():
    # Invert the sampler with the Chinese remainder theorem for each point of
    # the disk. Count full visits and one possibly incomplete final period.
    full, tail = divmod(371087, 31 * 37)
    count = 0
    for north in range(-11, 12):
        half = math.isqrt(121 - north * north)
        for east in range(-half, half + 1):
            x = ((east + 11) * pow(17, -1, 31)) % 31
            y = ((north + 16) * pow(23, -1, 37)) % 37
            phase = x + 31 * (((y - x) * pow(31, -1, 37)) % 37)
            count += full + (phase < tail)
    return count


def ticket_distances():
    weights = {(0, 1): 3, (1, 2): 5, (2, 3): 2, (3, 4): 6, (4, 5): 4,
               (5, 0): 7, (0, 3): 8, (2, 5): 3, (4, 1): 2}
    distance = {(s, s): 0 for s in range(6)}
    for length in range(2, 7):
        for path in itertools.permutations(range(6), length):
            edges = list(zip(path, path[1:]))
            if all(edge in weights for edge in edges):
                key = (path[0], path[-1])
                distance[key] = min(distance.get(key, 999), sum(weights[e] for e in edges))
    return cyclic(4100349, lambda i: distance[i % 6, i // 6], 36)


def zone_total():
    # Count 16-bit addresses in the two intervals, then invert the address
    # permutation to locate their visits in the partial capture.
    full, tail = divmod(6400259, 65536)
    inverse = pow(53, -1, 65536)
    return sum((7 if word >> 8 == 92 else 2) *
               (full + (((word - 17) * inverse) % 65536 < tail))
               for word in range(64 * 256, 96 * 256))


def varint_bytes():
    full, tail = divmod(26000039, 65536)
    complete = 128 + (16384 - 128) * 2 + (65536 - 16384) * 3
    rest = [(43 * i + 37) % 65536 for i in range(tail)]
    return full * complete + len(rest) + sum(v >= 128 for v in rest) + sum(v >= 16384 for v in rest)


answers = {
    "pure": covered_points(),
    "numpy": cyclic(5000231, lambda i: 5 <= i <= 27 or 61 <= i <= 63, 64),
    "scipy": ticket_distances(),
    "pandas": cyclic(5200359, lambda i: 34 <= (19 * i + 3) % 211 <= 71, 211),
    "npm": cyclic(4319, (0, 2, 2, 1).__getitem__, 4),
    "go": zone_total(),
    "rust": varint_bytes(),
    "dotnet": cyclic(500267, (0, 14, 16, 0).__getitem__, 4),
    "dynamic": cyclic(610027, (27, 15, 25, 10, 35).__getitem__, 5),
}
print(json.dumps({key: str(value) for key, value in answers.items()}, indent=2))
