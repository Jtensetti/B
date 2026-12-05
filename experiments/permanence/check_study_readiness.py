"""Audit public preparation receipts without starting or scoring either study."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def audit_sources(directory):
    receipt = read(directory / "source-availability.json")
    data = (directory / "old-source-receipts.jsonl.gz").read_bytes()
    require(receipt["ordered_receipts"] == "old-source-receipts.jsonl.gz", "wrong receipt filename")
    require(sha(data) == receipt["compressed_receipts_sha256"], "compressed source receipt hash differs")
    text = gzip.decompress(data)
    require(sha(text) == receipt["uncompressed_receipts_sha256"], "plain source receipt hash differs")
    rows = [json.loads(line) for line in text.splitlines()]
    require(len(rows) == receipt["old_archives"], "source receipt count differs")
    size, initial, unavailable = 0, 0, []
    for rank, row in enumerate(rows, start=1):
        require(row["rank"] == rank, f"source receipt sequence differs at rank {rank}")
        require(bool(re.fullmatch(r"[a-f0-9]{64}", row["old_sha256"])), f"invalid source hash at rank {rank}")
        require(type(row["verified"]) is bool, f"invalid verification status at rank {rank}")
        if row["verified"]:
            require(type(row["bytes"]) is int and row["bytes"] > 0, f"invalid source size at rank {rank}")
            size += row["bytes"]
            initial += row["first_acquisition"] == "verified"
        else:
            unavailable.append(rank)
    verified = len(rows) - len(unavailable)
    require(verified == receipt["verified_archives"] and size == receipt["verified_bytes"]
            and unavailable == receipt["unavailable_ranks"], "source availability totals differ")
    require(receipt["verified_via"] == {"published snapshot": initial, "fallback pool": verified - initial},
            "source acquisition totals differ")
    return {"receipts_verified": verified, "receipted_source_bytes": size,
            "unavailable": len(unavailable), "scope": "old-source availability, not enrolled cases or results"}


def audit_maintenance(repo):
    directory = repo / "experiments/maintenance-haiku/series-1"
    registration = read(directory / "registration.json")
    locked = (directory / "candidate-lock.json").read_bytes()
    require(sha(locked) == registration["candidate_lock_sha256"], "maintenance candidate-lock differs")
    lock = json.loads(locked)
    require(lock["model"] == registration["model"], "maintenance model differs")
    checked = 0
    for name, digest in lock["sha256"].items():
        if re.fullmatch(r"(dispatch|roster|stock)-stage-[1-5]", name):
            continue  # These hash the generated cases, not repository files.
        root = repo if name.startswith((".github/", "experiments/")) else directory
        path = (root / name).resolve()
        require(path.is_relative_to(repo.resolve()) and path.is_file(), f"missing maintenance input: {name}")
        require(sha(path.read_bytes()) == digest, f"maintenance input differs: {name}")
        checked += 1
    marker = directory / "START.json"
    if marker.is_file():
        start = read(marker)
        require(start["registration_sha256"] == sha((directory / "registration.json").read_bytes()),
                "maintenance start refers to a different registration")
    return {"registered_files_checked": checked, "start_marker_present": marker.is_file(),
            "recorded_image_expiry": registration["image_expires_at"],
            "scope": "registered preparation, not image availability or solver outcomes"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    base = args.repo
    print(json.dumps({
        "blind_source_receipts": audit_sources(base / "experiments/blind-library-upgrades/upstream-1"),
        "maintenance_registration": audit_maintenance(base)
    }, indent=2))


if __name__ == "__main__":
    main()
