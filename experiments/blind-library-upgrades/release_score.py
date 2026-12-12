"""Check released confirmatory-1 evidence. Never start a client or a study."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import blind_preflight as preflight
import evaluate
from evaluate import file_hash, require


SERIES = "confirmatory-1"
MARKER = "refs/tags/studies/blind-confirmatory-1-started"


def passed(score):
    # The registered scorer also writes a report on failed trials.
    return (score["cohort"] == "confirmatory" and score["meets_numeric_gate"] is True
            and score["detected"] == score["distinct_fault_groups"] == score["faults"] == 300
            and score["controls_accepted"] == score["controls"] == 300
            and score["conditional_lower_95"] >= .99)


def check_release(repo, args):
    release = preflight.git(repo, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}")
    require(release == args.release, "The release must match the fetched main commit")
    commit = preflight.git(repo, "rev-parse", "--verify", MARKER + "^{commit}")
    reg = (preflight.STUDY / SERIES / "registration.json").as_posix()
    require(preflight.git(repo, "diff", "--name-only", "--diff-filter=A", commit + "^", commit, "--", reg) == reg,
            "The attempt marker must identify the registration commit")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        root = preflight.snapshot(repo, commit, SERIES, work)
        registration = root / "registration.json"
        require(file_hash(registration) == args.registration_sha256, "Registration receipt differs")
        require(file_hash(root / "CUSTODY.md") == args.custody_sha256, "Custody receipt differs")
        payload = preflight.check_payload(root, SERIES)
        require(payload["engine"] == release, "The study used a different engine")
        # Score private snapshots of the unsealed inputs so both hash checks and
        # JSON parsing use the same bytes. Never accept a supplied score summary.
        data = SimpleNamespace(registration=registration, observations=work / "observations.json",
                               observations_sha256=args.observations_sha256, oracle=work / "oracle.json",
                               out=args.out)
        shutil.copyfile(args.observations, data.observations)
        shutil.copyfile(args.oracle, data.oracle)
        evaluate.score(data)
        score = evaluate.read(args.out)
    print(f"Engine {release}, registration commit {commit}")
    return passed(score)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("oracle", type=Path)
    for option in ("release", "registration-sha256", "custody-sha256", "observations-sha256"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if not check_release(evaluate.REPO, args):
            sys.exit("Numeric gate failed. The complete score is retained.")
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as err:
        sys.exit(f"Release evidence blocked: {err}")
    print("Numeric gate passed. Independent sampling, custody and publication order need external review.")


if __name__ == "__main__":
    main()
