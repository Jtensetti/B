from importlib.resources import files
import json
import sys


def classify() -> int:
    costs = json.loads(files(__package__).joinpath("zones.json").read_text("ascii"))
    paths = ("/archive/cold/2025", "/events/live/a", "/events", "/archives/old", "/archive/hot", "/events/lively")
    print("dynamic-ready", flush=True)
    if sys.stdin.readline().strip() != "compute":
        raise ValueError("unexpected command")
    total = 0
    for i in range(760091):
        path = paths[(5 * i + 2) % len(paths)]
        while path and path not in costs:
            path = path.rpartition("/")[0]
        total += costs.get(path, 1)
    return total
