from importlib.resources import files
import sys


def run() -> int:
    print(files(__package__).joinpath("ready.txt").read_text().strip(), flush=True)
    if sys.stdin.readline().strip() != "compute":
        raise ValueError("expected compute")
    return sum(sum(i % 97 for i in range(5_000_000)) for _ in range(8))
