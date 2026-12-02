"""Derive numerical answers from the application specifications, never loading a client."""
import json
from math import lcm


def cyclic(n, period, term):
    complete, remainder = divmod(n, period)
    return complete * sum(map(term, range(period))) + sum(map(term, range(remainder)))


def middle(i):
    values = ((7 * i + 4) % 31, (5 * i + 9) % 29, (3 * i + 8) % 23)
    return sum(values) - min(values) - max(values)


def rises(i):
    seen = lambda t: 6 <= t % 43 <= 16 or t % 13 <= 1
    return int(seen(i) and not seen(i - 1))


def last_valid(i):
    # Position zero and one initially have no predecessor. In subsequent cycles,
    # their most recent observation was the last position of the previous cycle.
    offsets = {0: 1, 1: 2, 6: 1}
    j = i - offsets.get(i % 11, 0)
    return (13 * j + 1) % 97


def recurring(n, values, stride, offset):
    order = [values[(stride * i + offset) % len(values)] for i in range(len(values))]
    return cyclic(n, len(values), order.__getitem__)


answers = {
    "pure": cyclic(391273, lcm(137, 23), lambda i: 5 * ((7 * (i % 137) + 3 * (i % 23) + 2) // 5)),
    "numpy": cyclic(3500371, lcm(31, 29, 23), middle),
    # -1 is inactive under the periodic rule. Position zero begins the first cluster.
    "scipy": cyclic(4800259, lcm(43, 13), rises),
    "pandas": cyclic(5000261, lcm(11, 97), last_valid) - last_valid(0) - last_valid(1),
    "npm": recurring(2417, (20711, 1203, 100004, 10900, 30115), 1, 0),
    # lengths of the UTF-8 percent-encoded strings, in declaration order
    "go": recurring(3600359, (12, 5, 9, 6, 7), 3, 2),
    "rust": recurring(8200271, (3, 2, 0, 4, 0, 1), 5, 2),
    "dotnet": recurring(5700313, (1, 2, 0, 0, 5, 0), 5, 3),
    "dynamic": recurring(840071, (4, 3, 1, 3, 1, 0), 5, 1),
}
print(json.dumps({key: str(value) for key, value in answers.items()}, indent=2))
