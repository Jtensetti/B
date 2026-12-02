from importlib.resources import files
import json
import sys


def visit() -> int:
    parents = json.loads(files(__package__).joinpath("parents.json").read_text("ascii"))
    leaves = ("deep-red", "low", "signal", "blue", "file", "root")
    print("dynamic-ready", flush=True)
    if sys.stdin.readline().strip() != "compute":
        raise ValueError("unexpected command")
    links = 0
    for i in range(840071):
        node = leaves[(5 * i + 1) % len(leaves)]
        while parents[node] is not None:
            links += 1
            node = parents[node]
    return links
