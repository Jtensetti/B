"""Collect the registered permanence measurement from one GitHub Actions run: python collect.py RUN_ID."""
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = "Jtensetti/B"
PLATFORMS = ["linux-amd64", "linux-arm64", "windows-amd64", "windows-arm64", "macos-amd64", "macos-arm64"]
HERE = Path(__file__).resolve().parent


def gh(path: str, raw: bool = False):
    out = subprocess.run(["gh", "api", path], capture_output=True, check=True).stdout
    return out if raw else json.loads(out)


def platform_verdict(files: dict[str, bytes], platform: str) -> dict:
    replay = json.loads(files.get("replay.json", b"null"))
    swaps = json.loads(files.get("swaps.json", b"null"))
    v = {"platform": platform, "replay": replay,
         "swaps": None if swaps is None else {k: swaps[k] for k in swaps if not isinstance(swaps[k], list)},
         "swap_tests_passed": "swap-tests.ok" in files,
         "offline_passed": ("offline.ok" in files) if platform.startswith("linux") else None}
    v["condition1"] = bool(replay and replay["editions"] >= 36 and replay["cases"] >= 485 and replay["differences"] == 0
                           and (v["offline_passed"] is not False))
    v["condition4"] = bool(swaps and v["swap_tests_passed"] and swaps["mutation_scenarios"] >= 10
                           and swaps["sealed_offline_passed"] == swaps["mutation_scenarios"]
                           and swaps["breaking_upgrades_blocked_and_preserved"] == swaps["mutation_scenarios"]
                           and swaps["zero_client_edit_adapter_upgrades_passed"] == swaps["mutation_scenarios"])
    return v


def main(run_id: str) -> None:
    run = gh(f"repos/{REPO}/actions/runs/{run_id}")
    artifacts = gh(f"repos/{REPO}/actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]
    verdicts = []
    for platform in PLATFORMS:
        match = [a for a in artifacts if a["name"] == f"permanence-{platform}"]
        files = {}
        if match:
            data = gh(f"repos/{REPO}/actions/artifacts/{match[0]['id']}/zip", raw=True)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files = {Path(n).name: z.read(n) for n in z.namelist()}
        verdicts.append(platform_verdict(files, platform))
    result = {"run_id": int(run_id), "head_sha": run["head_sha"], "run_attempt": run.get("run_attempt"),
              "condition1": all(v["condition1"] for v in verdicts),
              "condition4": all(v["condition4"] for v in verdicts), "platforms": verdicts}
    (HERE / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("head_sha", "condition1", "condition4")}))


if __name__ == "__main__":
    main(sys.argv[1])
