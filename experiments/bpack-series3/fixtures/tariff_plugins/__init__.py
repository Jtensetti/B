import json
import sys
from importlib.resources import files


def invoice() -> int:
    weights = json.loads(files(__package__).joinpath("weights.json").read_text())
    print("dynamic-ready", flush=True)
    if sys.stdin.readline().strip() != "compute":
        raise ValueError("unexpected command")
    return sum(weights[zone % len(weights)] for zone in range(6400013))
