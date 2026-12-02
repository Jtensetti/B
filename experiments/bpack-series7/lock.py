"""Hash Git blobs so Windows checkout line endings do not affect the registration."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BASE = HERE.relative_to(REPO).as_posix()
MARKER = BASE + "/START"
LOCK = BASE + "/LOCK.sha256"
SHARED = [
    ".github/workflows/bpack-series7.yml",
    "experiments/bpack-series2/series.py",
    "experiments/bpack-series5/transfer.py",
    "experiments/bpack-series6/setup_io.py",
    "experiments/bpack-series6/test_setup.py",
    "scripts/build_static_zstd.py",
    ".github/workflows/bpack-static-zstd.yml",
    "experiments/node-interop/package.json",
    "experiments/node-interop/package-lock.json",
]
SHARED += [
    "experiments/bpack-series3/" + name
    for name in (
        "common.py",
        "score.py",
        "firewall.ps1",
    )
]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=REPO)


def locked(ref):
    names = git("ls-files", "--", BASE).decode().splitlines()
    paths = sorted(set(SHARED + [p for p in names if p not in (LOCK, MARKER)]))
    return "".join(
        hashlib.sha256(git("show", ref + ":" + p)).hexdigest() + "  " + p + "\n"
        for p in paths
    ).encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["stage"]:
        sys.stdout.buffer.write(locked(""))
    elif sys.argv[1:] == ["guard"]:
        parent = git("rev-parse", "HEAD^").decode().strip()
        checked = (
            os.environ["GITHUB_EVENT_NAME"] == "push"
            and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and git("diff", "--name-status", "HEAD^", "HEAD").decode().splitlines()
            == ["A\t" + MARKER]
            and git("show", "HEAD:" + MARKER) == (parent + "\n").encode()
            and git("rev-list", "--count", "HEAD", "--", MARKER).strip() == b"1"
            and git("show", "HEAD:" + LOCK) == locked("HEAD")
        )
        if not checked:
            raise SystemExit("not the first sole marker on its registered parent")
        print("Verified registration", parent)
    else:
        raise SystemExit("stage or guard required")
