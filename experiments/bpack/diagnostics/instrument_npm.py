"""Insert a pre-call marker into an engineering copy of the frozen npm fixture."""
from pathlib import Path
import sys


def instrument(path):
    source = path.read_text(encoding="utf-8")
    call = 'let initialized = compatible(0)\n'
    if source.count(call) != 1 or "npm-before-call" in source:
        raise ValueError("Expected one uninstrumented first semver call")
    path.write_text(
        source.replace(call, 'let starting = signal.ready("npm-before-call")\n' + call),
        encoding="utf-8",
    )


if __name__ == "__main__":
    instrument(Path(sys.argv[1]))
