"""Stage the assembler's exact bytes before launching any registered application."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CASES = ("pure", "numpy", "scipy", "pandas", "npm", "go", "rust", "dotnet", "dynamic")


def matches(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == digest


def stage(root, receipt):
    book = json.loads((root / "deliveries.json").read_bytes())
    run_id = os.environ["GITHUB_RUN_ID"]
    if str(book["run_id"]) != run_id or book["revision"] != os.environ["GITHUB_SHA"] or book["attempt"] != 1:
        raise ValueError("foreign inventory")
    report = {"run_id": int(run_id), "attempt": 1, "revision": book["revision"],
              "platform": os.environ["STUDY_PLATFORM"], "cases": {}}
    for name in CASES:
        case = book["cases"].get(name, {})
        dest = root / (name + ".bpack")
        size = case.get("space", {}).get("bytes")
        digest = case.get("sha256")
        row = report["cases"][name] = {"expected_bytes": size, "expected_sha256": digest,
                                       "received": False, "transfer_attempts": []}
        if size and digest:
            row["received"] = matches(dest, size, digest)
            row["transfer_attempts"].append({"method": "actions download", "matches": row["received"]})
            for _ in range(2):
                if row["received"]:
                    break
                with tempfile.TemporaryDirectory(dir=root) as work:
                    candidate = Path(work) / dest.name
                    try:
                        result = subprocess.run(
                            ["gh", "run", "download", run_id, "--repo", os.environ["GITHUB_REPOSITORY"],
                             "--name", "sealed-program-" + name, "--dir", work],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600,
                        )
                        valid = matches(candidate, size, digest)
                        row["transfer_attempts"].append({"method": "gh download", "exit": result.returncode,
                                                         "matches": valid})
                        if valid:
                            os.replace(candidate, dest)
                            row["received"] = True
                    except (OSError, subprocess.TimeoutExpired) as error:
                        row["transfer_attempts"].append({"method": "gh download", "error": type(error).__name__})
        if not row["received"]:
            # The consumer sees an absent delivery for this row and records failure.
            dest.unlink(missing_ok=True)
        receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    stage(*(Path(s).resolve() for s in sys.argv[1:]))
