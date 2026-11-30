#!/usr/bin/env python3
"""Aggregate all Study D runs into results.json and README.md."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

STUDY_DIR = Path(__file__).resolve().parent
RUNS_DIR = STUDY_DIR / "runs"


def summarize_runs() -> dict[str, Any]:
    run_files = sorted(RUNS_DIR.glob("*.json"))
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in run_files]
    completed = [r for r in runs if r.get("completed")]

    by_lang: dict[str, dict[str, Any]] = {}
    by_task_lang: dict[str, dict[str, Any]] = {}

    for lang in ("b", "ts"):
        lruns = [r for r in completed if r["lang"] == lang]
        total_stages = 0
        builds_ok = 0
        pub_pass = pub_tot = 0
        hid_pass = hid_tot = 0
        total_rounds = 0
        total_lifecycle_tokens = 0
        total_final_tokens = 0
        purity_violations = 0
        failed_checks: list[dict[str, Any]] = []

        for r in lruns:
            run_life_toks = 0
            for s_idx in range(6):
                st = r["stages"][str(s_idx)]
                total_stages += 1
                if st["final_build_ok"]:
                    builds_ok += 1
                pub_pass += st["public_passed"]
                pub_tot += st["public_total"]
                hid_pass += st["hidden_passed"]
                hid_tot += st["hidden_total"]
                total_rounds += len(st["rounds"])
                run_life_toks += sum(rd["tokens"] for rd in st["rounds"])
                purity_violations += len(st.get("purity_violations", []))
                for kind, key in (("public", "public_final_results"), ("hidden", "hidden_final_results")):
                    for chk in st.get(key, []):
                        if not chk["passed"]:
                            failed_checks.append({
                                "run_id": r["run_id"],
                                "stage": s_idx,
                                "kind": kind,
                                "check": chk["name"],
                                "error": chk["error"],
                            })
            total_lifecycle_tokens += run_life_toks
            total_final_tokens += r["stages"]["5"]["final_tokens"]

        total_checks = pub_tot + hid_tot
        total_passed = pub_pass + hid_pass
        remaining_errors = total_checks - total_passed
        by_lang[lang] = {
            "runs": len(lruns),
            "stages": total_stages,
            "builds_ok": builds_ok,
            "rounds_used": total_rounds,
            "public_passed": pub_pass,
            "public_total": pub_tot,
            "hidden_passed": hid_pass,
            "hidden_total": hid_tot,
            "total_passed": total_passed,
            "total_checks": total_checks,
            "remaining_errors": remaining_errors,
            "pass_rate": round(total_passed / total_checks, 4) if total_checks else 0.0,
            "total_lifecycle_tokens": total_lifecycle_tokens,
            "mean_lifecycle_tokens": round(total_lifecycle_tokens / len(lruns), 1) if lruns else 0.0,
            "total_final_tokens": total_final_tokens,
            "mean_final_tokens": round(total_final_tokens / len(lruns), 1) if lruns else 0.0,
            "guide_tokens": lruns[0]["guide_tokens"] if lruns else 0,
            "purity_violations": purity_violations,
            "failed_checks": failed_checks,
        }

    tasks = sorted({r["task_id"] for r in completed})
    for tid in tasks:
        by_task_lang[tid] = {}
        for lang in ("b", "ts"):
            truns = [r for r in completed if r["task_id"] == tid and r["lang"] == lang]
            t_pass = t_tot = t_life = t_fin = t_rounds = 0
            for r in truns:
                for s_idx in range(6):
                    st = r["stages"][str(s_idx)]
                    t_pass += st["public_passed"] + st["hidden_passed"]
                    t_tot += st["public_total"] + st["hidden_total"]
                    t_rounds += len(st["rounds"])
                    t_life += sum(rd["tokens"] for rd in st["rounds"])
                t_fin += r["stages"]["5"]["final_tokens"]
            by_task_lang[tid][lang] = {
                "runs": len(truns),
                "remaining_errors": t_tot - t_pass,
                "total_passed": t_pass,
                "total_checks": t_tot,
                "rounds_used": t_rounds,
                "total_lifecycle_tokens": t_life,
                "mean_lifecycle_tokens": round(t_life / len(truns), 1) if truns else 0.0,
                "mean_final_tokens": round(t_fin / len(truns), 1) if truns else 0.0,
            }

    return {
        "study": "Study D — Interactive Web Lifecycle (B 0.21 vs TypeScript + HTML + CSS)",
        "completed_runs": len(completed),
        "total_runs_found": len(runs),
        "by_lang": by_lang,
        "by_task": by_task_lang,
    }


def write_outputs(summary: dict[str, Any]) -> None:
    (STUDY_DIR / "results.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    b = summary["by_lang"]["b"]
    ts = summary["by_lang"]["ts"]
    ratio_life = (b["total_lifecycle_tokens"] / ts["total_lifecycle_tokens"]) if ts["total_lifecycle_tokens"] else 0.0
    ratio_fin = (b["total_final_tokens"] / ts["total_final_tokens"]) if ts["total_final_tokens"] else 0.0
    lines = [
        "# Study D Results: Interactive Web Lifecycle (B 0.21 vs Strict TypeScript + HTML + CSS)",
        "",
        f"Completed runs: **{summary['completed_runs']}** (3 interactive web apps × 6 stages × 3 independent solvers per stack = 54 B stages + 54 TS+HTML+CSS stages, graded in real headless Chromium via Playwright).",
        "",
        "## Headline Summary",
        "",
        "| Metric | B 0.21 (`b build --strict --target web`) | TypeScript (`tsc --strict`) + HTML + CSS |",
        "|---|---:|---:|",
        f"| Completed runs / stages | {b['runs']} runs / {b['stages']} stages | {ts['runs']} runs / {ts['stages']} stages |",
        f"| Clean builds across stages | {b['builds_ok']} / {b['stages']} | {ts['builds_ok']} / {ts['stages']} |",
        f"| Total `./submit` rounds used (max {b['stages']*3}) | {b['rounds_used']} | {ts['rounds_used']} |",
        f"| Public + Hidden Chromium checks passed | **{b['total_passed']} / {b['total_checks']}** ({b['pass_rate']*100:.1f}%) | {ts['total_passed']} / {ts['total_checks']} ({ts['pass_rate']*100:.1f}%) |",
        f"| **Remaining errors (failed checks)** | **{b['remaining_errors']}** | **{ts['remaining_errors']}** |",
        f"| **Total lifecycle output tokens (`o200k_base`)** | **{b['total_lifecycle_tokens']:,}** ({ratio_life*100:.1f}% of TS) | {ts['total_lifecycle_tokens']:,} |",
        f"| Mean lifecycle tokens / run | {b['mean_lifecycle_tokens']:,.1f} | {ts['mean_lifecycle_tokens']:,.1f} |",
        f"| Mean final Stage 5 tokens / app | **{b['mean_final_tokens']:,.1f}** ({ratio_fin*100:.1f}% of TS) | {ts['mean_final_tokens']:,.1f} |",
        f"| Learning guide (`o200k_base` tokens, cap ≤ 2,000) | **{b['guide_tokens']:,}** | {ts['guide_tokens']:,} |",
        f"| Raw inline HTML/CSS/JS violations (Condition 5) | **{b['purity_violations']}** | N/A |",
        "",
        "## Breakdown by Application",
        "",
        "| App | B Remaining Errors | TS Remaining Errors | B Mean Lifecycle Tokens | TS Mean Lifecycle Tokens | B Mean Final Tokens | TS Mean Final Tokens |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for tid, row in summary["by_task"].items():
        rb, rt = row["b"], row["ts"]
        lines.append(
            f"| `{tid}` | **{rb['remaining_errors']}** ({rb['total_passed']}/{rb['total_checks']}) | {rt['remaining_errors']} ({rt['total_passed']}/{rt['total_checks']}) "
            f"| **{rb['mean_lifecycle_tokens']:,.1f}** | {rt['mean_lifecycle_tokens']:,.1f} | **{rb['mean_final_tokens']:,.1f}** | {rt['mean_final_tokens']:,.1f} |"
        )

    if b["failed_checks"] or ts["failed_checks"]:
        lines.extend(["", "## Remaining Failures Detail", ""])
        for lang_label, fcs in (("B 0.21", b["failed_checks"]), ("TypeScript + HTML + CSS", ts["failed_checks"])):
            lines.append(f"### {lang_label} ({len(fcs)} failure(s))")
            if not fcs:
                lines.append("- None.")
            else:
                for fc in fcs:
                    lines.append(f"- `{fc['run_id']}` Stage {fc['stage']} ({fc['kind']}/{fc['check']}): {fc['error']}")
            lines.append("")

    (STUDY_DIR / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    summary = summarize_runs()
    write_outputs(summary)
    b = summary["by_lang"]["b"]
    ts = summary["by_lang"]["ts"]
    print(f"Completed: {summary['completed_runs']}/{summary['total_runs_found']}")
    print(f"B  : errors={b['remaining_errors']} ({b['total_passed']}/{b['total_checks']}), lifecycle_tokens={b['total_lifecycle_tokens']}, final_mean={b['mean_final_tokens']}, rounds={b['rounds_used']}, purity_viol={b['purity_violations']}")
    print(f"TS : errors={ts['remaining_errors']} ({ts['total_passed']}/{ts['total_checks']}), lifecycle_tokens={ts['total_lifecycle_tokens']}, final_mean={ts['mean_final_tokens']}, rounds={ts['rounds_used']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
