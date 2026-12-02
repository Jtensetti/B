from bisect import bisect_left
from importlib.resources import files
import json
import sys


def waiting_minutes() -> int:
    departures = json.loads(files(__package__).joinpath("departures.json").read_text("ascii"))
    tomorrow = departures[0] + 1440
    print("dynamic-ready", flush=True)
    if sys.stdin.readline().strip() != "compute":
        raise ValueError("unexpected command")
    total = 0
    for i in range(3930167):
        minute = (37 * i + 13) % 1440
        pos = bisect_left(departures, minute)
        next_departure = tomorrow if pos == len(departures) else departures[pos]
        total += next_departure - minute
    return total
