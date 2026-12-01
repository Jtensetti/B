"""Verify the immutable staged registration and first START for the GitHub workflow."""
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SERIES = HERE.relative_to(REPO).as_posix()
REG = SERIES + "/registration.json"
START = SERIES + "/START.json"
WORKFLOW = ".github/workflows/maintenance-haiku.yml"
CHECKS = "experiments/sibling/checks.py"


def command(*args):
    return subprocess.check_output(args, cwd=REPO, text=True).strip()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def first_add(path):
    additions = command("git", "log", "--format=%H", "--diff-filter=A", "--", path).splitlines()
    require(len(additions) == 1, f"{path} must have exactly one addition in history")
    return additions[0]


def check_frozen(revision):
    require(len(revision) == 40 and all(c in "0123456789abcdef" for c in revision), "invalid prepared revision")
    command("git", "merge-base", "--is-ancestor", revision, "HEAD")
    command("git", "diff", "--quiet", revision, "HEAD", "--", SERIES, WORKFLOW, CHECKS,
            ":(exclude)" + REG, ":(exclude)" + START)


def api(path):
    return json.loads(command("gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/" + path))


def trusted_run(run_id):
    require(type(run_id) is int and run_id > 0, "invalid workflow run ID")
    run = api(f"runs/{run_id}")
    require(run["conclusion"] == "success" and run["head_branch"] == "main" and run["path"] == WORKFLOW,
            "workflow run must have completed successfully on main")
    return run


def receipt(run_id, name, filename):
    with tempfile.TemporaryDirectory() as d:
        command("gh", "run", "download", str(run_id), "-R", os.environ["GITHUB_REPOSITORY"],
                "-n", name, "-D", d)
        return json.loads((Path(d) / filename).read_text())


def verify_registration(reg):
    prepared = reg["prepared_commit"]
    check_frozen(prepared)
    run = trusted_run(reg["prepare_run_id"])
    require(run["head_sha"] == prepared, "image was prepared at another commit")
    require(receipt(run["id"], "maintenance-image-receipt", "registration.json") == reg,
            "registration must match the preparation receipt verbatim")
    require(reg["candidate_lock_sha256"] == sha(HERE / "candidate-lock.json"), "candidate checksum mismatch")
    image = api(f"artifacts/{int(reg['image_artifact_id'])}")
    require(image["name"] == "maintenance-image" and not image["expired"]
            and image["workflow_run"]["id"] == run["id"] and image["expires_at"] == reg["image_expires_at"],
            "registered image unavailable or metadata differs")
    for field in ("image_id", "image_tar_sha256"):
        value = reg[field].removeprefix("sha256:") if field == "image_id" else reg[field]
        require(len(value) == 64 and all(c in "0123456789abcdef" for c in value), f"invalid {field}")
    print("Registered offline image expires at", image["expires_at"])
    return {"run": run["id"], "artifact": image["id"], "image": reg["image_id"], "sha": reg["image_tar_sha256"]}


def gate():
    path = REPO / REG
    if not path.exists():
        require(not (REPO / START).exists(), "START cannot precede registration")
        return {"mode": "prepare"}
    reg = json.loads(path.read_text())
    registered = first_add(REG)
    require(command("git", "rev-parse", registered + ":" + REG) == command("git", "rev-parse", "HEAD:" + REG),
            "registration was modified")
    start = REPO / START
    head = command("git", "rev-parse", "HEAD")
    changed = command("git", "diff", "--name-only", "HEAD^", "HEAD").splitlines()
    if start.exists():
        if first_add(START) != head or os.environ["GITHUB_EVENT_NAME"] != "push":
            return {"mode": "closed"}
        require(changed == [START], "START must be the sole change")
        expected = json.loads(start.read_text())
        require(expected["registration_sha256"] == sha(path), "START does not identify this registration")
        ready = trusted_run(expected["readiness_run_id"])
        check_frozen(ready["head_sha"])
        require(receipt(ready["id"], "maintenance-haiku-available", "ready.json") ==
                {"registration_sha256": sha(path), "model": reg["model"]}, "missing provider readiness receipt")
        return {"mode": "measure", **verify_registration(reg)}
    if head == registered and os.environ["GITHUB_EVENT_NAME"] == "push":
        require(changed == [REG], "registration must be the sole change")
        return {"mode": "registered", **verify_registration(reg)}
    if os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch":
        return {"mode": "ready", **verify_registration(reg)}
    return {"mode": "closed"}


if __name__ == "__main__":
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for key, value in gate().items():
            print(f"{key}={value}", file=out)
