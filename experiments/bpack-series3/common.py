"""Definitions shared by the sealing, recipient and scoring programs."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CASES = ("pure", "numpy", "scipy", "pandas", "npm", "go", "rust", "dotnet", "dynamic")
PLATFORMS = (
    "linux-amd64",
    "linux-arm64",
    "windows-amd64",
    "windows-arm64",
    "macos-amd64",
    "macos-arm64",
)
PAIRS = 7
SEAL_PYTHON = (3, 14, 5)
RECIPIENT_PYTHON = (3, 14, 10)
SEAL_NODE = "v24.11.1"
RECIPIENT_NODE = "v25.2.1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def lane():
    system = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}[
        platform.system()
    ]
    cpu = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64", "amd64": "amd64"}[
        platform.machine().lower()
    ]
    expected = os.environ["STUDY_PLATFORM"]
    require(
        f"{system}-{cpu}" == expected
        and os.environ["RUNNER_ARCH"] == {"arm64": "ARM64", "amd64": "X64"}[cpu],
        f"interpreter or runner hardware mismatch for {expected}",
    )
    return expected


def native_target(lane_id):
    os_id, arch = lane_id.split("-")
    return ("darwin" if os_id == "macos" else os_id, arch)


def provenance():
    require(
        os.environ["GITHUB_RUN_ATTEMPT"] == "1"
        and os.environ["GITHUB_REF"] == "refs/heads/main"
        and os.environ["RUNNER_ENVIRONMENT"] == "github-hosted",
        "requires the first registered hosted run",
    )
    return dict(
        run_id=int(os.environ["GITHUB_RUN_ID"]),
        attempt=1,
        revision=os.environ["GITHUB_SHA"],
    )


def historical_tools():
    path = HERE.parent / "bpack-series2/series.py"
    spec = importlib.util.spec_from_file_location("series2_primitives", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
