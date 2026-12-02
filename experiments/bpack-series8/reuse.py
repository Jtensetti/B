"""Install only the frozen measurement modules needed by the current role."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
S3 = HERE.parent / "bpack-series3"
S6 = HERE.parent / "bpack-series6"
S7 = HERE.parent / "bpack-series7"
INPUTS = {
    "seal": [S3/"common.py", S7/"seal.py", S7/"assemble.py", S7/"profiles.py",
             S7/"test_profiles.py", S7/"engines.json"],
    "assemble": [S3/"common.py", S7/"assemble.py", S7/"profiles.py"],
    "recipient": [S3/"common.py", S3/"firewall.ps1", S6/"setup_io.py", S7/"recipient.py"],
    "grade": [S3/"common.py", S3/"score.py"],
}


def stage(role):
    for item in INPUTS[role]:
        with item.open("rb") as source, (HERE/item.name).open("xb") as target:
            shutil.copyfileobj(source, target)


if __name__ == "__main__":
    stage(sys.argv[1])
