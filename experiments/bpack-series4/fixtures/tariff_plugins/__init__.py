import csv
import sys
from bisect import bisect_right
from importlib.resources import files


def settle() -> int:
    with files(__package__).joinpath("bands.csv").open("r", encoding="ascii") as table:
        rows = list(csv.DictReader(table))
    breaks = [int(r["lower"]) for r in rows]
    charges = [int(r["charge"]) for r in rows]
    print("dynamic-ready", flush=True)
    if sys.stdin.readline().strip() != "compute":
        raise ValueError("unexpected command")
    return sum(
        charges[bisect_right(breaks, (i * 17 + 2) % 251) - 1] for i in range(5400131)
    )
