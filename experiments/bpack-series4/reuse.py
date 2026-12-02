"""Materialize the registered series-3 measurement code beside the new inputs in CI."""

from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent / "bpack-series3"
METHOD = (
    "common.py",
    "seal.py",
    "assemble.py",
    "recipient.py",
    "score.py",
    "firewall.ps1",
)


def stage():
    # The archived programs resolve fixtures and answers relative to their own file.
    # No prior cases, answers, reports or artifacts are copied into this series.
    for name in METHOD:
        path = HERE / name
        with (ORIGINAL / name).open("rb") as source, path.open("xb") as target:
            shutil.copyfileobj(source, target)


if __name__ == "__main__":
    stage()
