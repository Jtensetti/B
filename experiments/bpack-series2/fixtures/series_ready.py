"""Announce readiness on a pipe. B's print is block-buffered when stdout is not a terminal."""
import sys


def ready(label: str) -> int:
    sys.stdout.write(label + "\n")
    sys.stdout.flush()
    return 0
