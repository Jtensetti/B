"""Collect the six platform reports of one workflow run: python collect.py RUN_ID.

Writes results.json beside this file and prints a summary. Every check is kept; conditions are
judged per platform and package, never on averages.
"""
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLATFORMS = ["linux-amd64", "linux-arm64", "windows-amd64", "windows-arm64", "macos-arm64", "macos-amd64"]
PRESERVATION = {"correct_results", "offline", "concurrent_starts", "toolchains_absent"}


def gh(*args):
    return subprocess.check_output(["gh", "api", *args])


def main(run_id):
    run = json.loads(gh(f"repos/Jtensetti/B/actions/runs/{run_id}"))
    artifacts = json.loads(gh(f"repos/Jtensetti/B/actions/runs/{run_id}/artifacts"))["artifacts"]
    reports = {}
    for platform in PLATFORMS:
        match = [a for a in artifacts if a["name"] == f"series2-{platform}"]
        if not match:
            reports[platform] = None
            continue
        with zipfile.ZipFile(io.BytesIO(gh(f"repos/Jtensetti/B/actions/artifacts/{match[0]['id']}/zip"))) as z:
            name = f"{platform}.json"
            reports[platform] = json.loads(z.read(name)) if name in z.namelist() else None
    summary = {"run": run_id, "commit": run["head_sha"], "attempt": run["run_attempt"], "platforms": {}}
    for platform, report in reports.items():
        if report is None or report.get("smoke"):
            summary["platforms"][platform] = {"measured": False}
            continue
        checks = report["checks"]
        summary["platforms"][platform] = {
            "measured": True,
            "condition2": all(c["passed"] for c in checks if c["metric"] in PRESERVATION),
            "condition3": all(c["passed"] for c in checks if c["metric"] not in PRESERVATION),
            "overruns": report["overruns"],
        }
    measured = [p for p in summary["platforms"].values() if p["measured"]]
    summary["condition2"] = len(measured) == 6 and all(p["condition2"] for p in measured)
    summary["condition3"] = len(measured) == 6 and all(p["condition3"] for p in measured)
    (HERE / "results.json").write_text(json.dumps({"summary": summary, "reports": reports}, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
