"""Materialize the registered series-3 measurement code beside the new inputs in CI."""

from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent / "bpack-series3"
METHOD = (
    "common.py",
    "score.py",
    "firewall.ps1",
)


def stage():
    # The archived programs resolve fixtures and answers relative to their own file.
    # No prior cases, answers, reports or artifacts are copied into this series.
    inputs = [ORIGINAL / name for name in METHOD]
    inputs += [HERE.parent / "bpack-series6" / name for name in ("setup_io.py", "test_setup.py")]
    for item in inputs:
        with item.open("rb") as source, (HERE / item.name).open("xb") as target:
            shutil.copyfileobj(source, target)


if __name__ == "__main__":
    stage()
