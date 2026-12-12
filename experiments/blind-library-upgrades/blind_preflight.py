"""Check the exact local custody commit before its one-use push. Runs no providers."""
import argparse
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

import evaluate
from evaluate import file_hash, require


STUDY = Path("experiments/blind-library-upgrades")
PLANS = {
    "confirmatory-1": "599f6f335653a8c7ad56c41ce221d75ef2dd9b293cf77682fdac41ce2b51364c",
    "upstream-1": "1c990e109444b852f28696aae25a0496d234f72a9fd9ec9d46e4bdba62a759c5",
}
METHOD = "36e4db28f62ea5657603a2478fc103b6dbc64fa54269ffca138c7ac6f1fdad82"
UPSTREAM_ENGINE = "e747a18d4ae297c143acbddee664f4421118f034"


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def snapshot(repo, revision, series, destination):
    # Running inventory() in the working tree would silently count ignored npm files.
    path = destination / "tree.zip"
    git(repo, "archive", "--format=zip", "-o", str(path), revision, "--",
        (STUDY / series).as_posix(), (STUDY / "evaluate.py").as_posix(), (STUDY / "PROTOCOL.md").as_posix())
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            require(not stat.S_ISLNK(entry.external_attr >> 16), "Symlink in study")
            require(Path(entry.filename).name.lower() not in {"oracle.json", "witnesses.json"},
                    "Keep oracle and witnesses private until observation commitment")
        archive.extractall(destination)
    return destination / STUDY / series


def check_payload(root, series):
    registration = root / "registration.json"
    require(registration.is_file(), "No committed registration")
    reg = evaluate.registration(registration)
    method = [file_hash(root.parent / name) for name in ("PROTOCOL.md", "evaluate.py")]
    require(evaluate.digest(evaluate.canonical(method)) == reg["method_sha256"] == METHOD,
            "The committed protocol or assessor differs")
    require(file_hash(root / "PLAN.md") == reg["plan_sha256"] == PLANS[series], "Plan differs")
    require(reg["cohort"] == "confirmatory" and evaluate.HEX.fullmatch(reg["oracle_sha256"]),
            "Use the confirmatory cohort and a private oracle digest")
    require(re.fullmatch(r"[a-f0-9]{40}", reg["engine"]), "Invalid engine revision")
    require(evaluate.inventory(root / "cases") == reg["cases"],
            "Committed corpus differs from registration (check ignored node_modules files)")
    require(len(reg["cases"]) == 600, "Expected 600 unlabeled cases")
    if series == "confirmatory-1":
        require(all(re.fullmatch("[0-9a-f]{6}", cid) for cid in reg["cases"]), "Invalid opaque ID")
        require((root / "CUSTODY.md").read_text().strip(), "Missing custody record")
    else:
        require(reg["engine"] == UPSTREAM_ENGINE, "Wrong upstream engine")
        versions = evaluate.read(root / "versions.json")
        require(isinstance(versions, dict), "Invalid versions.json")
        # Rust stable has no fixed minor in the plan. Numeric pins exclude prerelease labels.
        prefixes = {"python": "3.12.", "node": "24.", "go": "1.24.", "rust": "", "dotnet": "8."}
        for host, prefix in prefixes.items():
            value = versions.get(host)
            require(isinstance(value, str) and value.startswith(prefix)
                    and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value),
                    f"Pin {host} to an exact release matching {prefix or 'stable'}")
        # Catch empty and unhashed locks locally. pip verifies individual pins and bytes in CI.
        lines = (root / "requirements.lock").read_text(encoding="utf-8").splitlines()
        lock = "\n".join(re.split(r"\s+#", line)[0] for line in lines if not line.lstrip().startswith("#"))
        hashes = re.findall(r"(?:--hash[= ]|#)sha(256|384|512)[:=]([A-Fa-f0-9]+)\b", lock)
        require(any(4 * len(value) == int(bits) for bits, value in hashes),
                "Missing dependency hashes in requirements.lock")
    return {"engine": reg["engine"], "registration_sha256": file_hash(registration),
            "unlabeled_cases": len(reg["cases"])}


def check_commit(repo, series):
    revision = git(repo, "rev-parse", "HEAD")
    reg = (STUDY / series / "registration.json").as_posix()
    require(git(repo, "diff", "--name-only", "--diff-filter=A", revision + "^", revision, "--", reg) == reg,
            "The tip must add registration.json in the one-use push")
    with tempfile.TemporaryDirectory() as tmp:
        result = check_payload(snapshot(repo, revision, series, Path(tmp)), series)
    git(repo, "cat-file", "-e", result["engine"] + "^{commit}")
    return {**result, "commit": revision, "destination": f"custody/blind-{series}",
            "scope": "local files only, no label, independence, remote or measurement checks"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", choices=PLANS)
    try:
        print(json.dumps(check_commit(evaluate.REPO, parser.parse_args().series), indent=2))
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        sys.exit(f"Preflight blocked: {exc}")
