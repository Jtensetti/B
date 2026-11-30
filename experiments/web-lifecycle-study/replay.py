#!/usr/bin/env python3
"""Deterministic replay verifier for Study D.

Re-compiles every archived Stage 5 snapshot (and optionally every Stage 0..5 snapshot with --all-stages)
from `runs/snapshots/` using real `b build --strict --target web` / `tsc --strict`, re-checks purity and
o200k_base token counts, and re-executes all public + hidden Playwright oracles in real headless Chromium.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

STUDY_DIR = Path(__file__).resolve().parent
RUNS_DIR = STUDY_DIR / "runs"

sys.path.insert(0, str(STUDY_DIR))
from harness import build_app, check_b_purity, collect_source_text, run_playwright_checks  # noqa: E402
from tasks import TASKS  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all-stages", action="store_true", help="Replay all 6 stages (0..5); default replays Stage 5 final apps")
    args = parser.parse_args(argv)

    run_files = sorted(RUNS_DIR.glob("*.json"))
    if not run_files:
        print("No run logs found in runs/", file=sys.stderr)
        return 1

    mismatches = 0
    checked_stages = 0
    stages_to_check = range(6) if args.all_stages else [5]

    with tempfile.TemporaryDirectory(prefix="study_d_replay_") as tmp:
        tmp_root = Path(tmp)
        for rf in run_files:
            log = json.loads(rf.read_text(encoding="utf-8"))
            if not log.get("completed"):
                continue
            run_id = log["run_id"]
            lang = log["lang"]
            task = TASKS[log["task_id"]]

            for s_idx in stages_to_check:
                src_snap = RUNS_DIR / "snapshots" / run_id / f"stage_{s_idx}" / "src"
                if not src_snap.exists():
                    print(f"MISSING SNAPSHOT: {src_snap}")
                    mismatches += 1
                    continue
                work = tmp_root / f"{run_id}__s{s_idx}"
                shutil.copytree(src_snap, work)
                _, per_file = collect_source_text(work, lang)
                toks = sum(per_file.values())
                purity = check_b_purity(work) if lang == "b" else []
                ok, msg, html_path = build_app(work, lang)
                spec = task.stages[s_idx]
                if ok and html_path is not None:
                    res = run_playwright_checks(html_path, spec.public_checks + spec.hidden_checks)
                    passed = sum(1 for r in res if r["passed"])
                    total = len(res)
                else:
                    passed = 0
                    total = len(spec.public_checks) + len(spec.hidden_checks)

                rec = log["stages"][str(s_idx)]
                rec_passed = rec["public_passed"] + rec["hidden_passed"]
                rec_toks = rec["final_tokens"]
                checked_stages += 1
                if passed != rec_passed or toks != rec_toks or bool(purity) != bool(rec.get("purity_violations")):
                    print(f"MISMATCH {run_id} stage {s_idx}: replay passed={passed}/{total} toks={toks} vs logged passed={rec_passed}/{total} toks={rec_toks}")
                    mismatches += 1
                else:
                    print(f"OK {run_id:42s} stage={s_idx} build={'OK' if ok else 'FAIL'} checks={passed}/{total} tokens={toks}")

    print(f"\nReplay verified {checked_stages} stage snapshot(s): {mismatches} mismatch(es).")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
