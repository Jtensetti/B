#!/usr/bin/env python3
"""Study D harness: 3 interactive web apps x 6 stages x 2 stacks (B 0.21 vs TS+HTML+CSS).

Enforces:
  - Starting from empty source file(s) at Stage 0
  - Max 3 ./submit rounds per stage
  - Real compilers (`b build --strict --target web` vs `tsc --strict`)
  - Condition 5 purity gate for B (no raw HTML/CSS/JS strings)
  - Real headless Chromium (Playwright) public checks on ./submit and hidden+public oracles on ./advance
  - Exact o200k_base token accounting across all source files on every round
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

STUDY_DIR = Path(__file__).resolve().parent
ROOT = STUDY_DIR.parents[1]
WORKSPACES_DIR = STUDY_DIR / "workspaces"
RUNS_DIR = STUDY_DIR / "runs"
TSC_BIN = ROOT / "experiments" / "sibling-study" / "tools" / "node_modules" / ".bin" / "tsc"
TOKENIZER_DIR = ROOT / "experiments" / "sibling-study" / "tools"
CHROME_BIN = Path("/usr/bin/google-chrome")
MAX_ROUNDS = 3

sys.path.insert(0, str(STUDY_DIR))
from tasks import TASKS, StageSpec, TaskSpec  # noqa: E402

FORBIDDEN_B_PATTERNS = (
    (r"<\s*(?:div|span|button|input|select|svg|script|style|html|head|body|table|form|h[1-6]|p)\b", "raw HTML tag"),
    (r"\binnerHTML\b|\bouterHTML\b|\bdocument\.", "raw DOM/JS reference"),
    (r"\beval\s*\(|\bexec\s*\(", "raw eval/exec"),
)


def count_o200k_tokens(text: str) -> int:
    proc = subprocess.run(
        ["node", "-e", "const fs=require('fs');const {encode}=require('gpt-tokenizer');const s=fs.readFileSync(0,'utf8');process.stdout.write(String(encode(s).length));"],
        input=text,
        cwd=str(TOKENIZER_DIR),
        capture_output=True,
        text=True,
        check=True,
    )
    return int(proc.stdout.strip())


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_b_purity(workspace: Path) -> list[str]:
    violations: list[str] = []
    for bee in sorted(workspace.glob("*.bee")):
        src = bee.read_text(encoding="utf-8")
        for pat, desc in FORBIDDEN_B_PATTERNS:
            if re.search(pat, src, flags=re.IGNORECASE):
                violations.append(f"{bee.name}: forbidden {desc}")
    return violations


def collect_source_text(workspace: Path, lang: str) -> tuple[str, dict[str, int]]:
    per_file: dict[str, int] = {}
    parts: list[str] = []
    if lang == "b":
        files = sorted(workspace.glob("*.bee"))
    else:
        files = [workspace / name for name in ("index.html", "styles.css", "app.ts") if (workspace / name).exists()]
    for f in files:
        txt = f.read_text(encoding="utf-8")
        per_file[f.name] = count_o200k_tokens(txt)
        parts.append(txt)
    return "\n".join(parts), per_file


def build_app(workspace: Path, lang: str) -> tuple[bool, str, Path | None]:
    dist_dir = workspace / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    out_html = dist_dir / "index.html"

    if lang == "b":
        sol = workspace / "solution.bee"
        if not sol.exists() or not sol.read_text(encoding="utf-8").strip():
            return False, "solution.bee is empty", None
        purity = check_b_purity(workspace)
        if purity:
            return False, "E_PURITY: " + "; ".join(purity), None
        proc = subprocess.run(
            [sys.executable, "-m", "b_lang.cli", "build", str(sol), "--strict", "--target", "web", "-o", str(out_html)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout).strip()
            return False, msg, None
        return True, "compiled B -> dist/index.html", out_html

    # TypeScript + HTML + CSS
    html_file = workspace / "index.html"
    css_file = workspace / "styles.css"
    ts_file = workspace / "app.ts"
    for req in (html_file, css_file, ts_file):
        if not req.exists() or not req.read_text(encoding="utf-8").strip():
            return False, f"{req.name} is empty", None

    proc = subprocess.run(
        [
            str(TSC_BIN),
            "--strict",
            "--noImplicitReturns",
            "--noFallthroughCasesInSwitch",
            "--target", "ES2022",
            "--lib", "ES2022,DOM",
            "--outDir", str(dist_dir),
            str(ts_file),
        ],
        cwd=str(workspace),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        msg = (proc.stdout + "\n" + proc.stderr).strip()
        return False, msg, None

    js_file = dist_dir / "app.js"
    if not js_file.exists():
        return False, "tsc succeeded but dist/app.js was not produced", None

    html_raw = html_file.read_text(encoding="utf-8")
    css_raw = css_file.read_text(encoding="utf-8")
    js_raw = js_file.read_text(encoding="utf-8").replace("</script>", "<\\/script>")

    # Strip external styles.css link and app.js script references, then inline cleanly
    bundled = re.sub(r'<link[^>]+href=["\']\.?/?styles\.css["\'][^>]*>', "", html_raw, flags=re.IGNORECASE)
    bundled = re.sub(r'<script[^>]+src=["\']\.?/?(?:dist/)?app\.js["\'][^>]*>\s*</script>', "", bundled, flags=re.IGNORECASE)
    style_tag = f"<style>\n{css_raw}\n</style>"
    script_tag = f"<script>\n{js_raw}\n</script>"
    if "</head>" in bundled.lower():
        bundled = re.sub(r"</head>", lambda _: style_tag + "\n</head>", bundled, count=1, flags=re.IGNORECASE)
    else:
        bundled = style_tag + "\n" + bundled
    if "</body>" in bundled.lower():
        bundled = re.sub(r"</body>", lambda _: script_tag + "\n</body>", bundled, count=1, flags=re.IGNORECASE)
    else:
        bundled = bundled + "\n" + script_tag

    out_html.write_text(bundled, encoding="utf-8")
    return True, "compiled TS+HTML+CSS -> dist/index.html", out_html


def run_playwright_checks(html_path: Path, checks: tuple[tuple[str, Any], ...]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    uri = html_path.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(CHROME_BIN), headless=True, args=["--no-sandbox"])
        try:
            for name, fn in checks:
                errors: list[str] = []
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.set_default_timeout(4000)
                page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
                page.on("console", lambda msg: errors.append(f"console.error: {msg.text}") if msg.type == "error" else None)
                try:
                    page.goto(uri, wait_until="load")
                    fn(page)
                    if errors:
                        raise AssertionError("; ".join(errors))
                    results.append({"name": name, "passed": True, "error": None})
                except Exception as exc:
                    results.append({"name": name, "passed": False, "error": str(exc).splitlines()[0][:260]})
                finally:
                    page.close()
        finally:
            browser.close()
    return results


def _run_log_path(run_id: str) -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    return RUNS_DIR / f"{run_id}.json"


def _load_log(run_id: str) -> dict[str, Any]:
    return json.loads(_run_log_path(run_id).read_text(encoding="utf-8"))


def _save_log(run_id: str, data: dict[str, Any]) -> None:
    _run_log_path(run_id).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_stage_md(workspace: Path, task: TaskSpec, stage_idx: int) -> None:
    spec = task.stages[stage_idx]
    lines = [
        f"# {task.title} — Stage {stage_idx} of {len(task.stages) - 1}",
        "",
        spec.prompt.strip(),
        "",
        f"Budget for this stage: at most **{MAX_ROUNDS}** `./submit` runs. When satisfied (or out of rounds), run `./advance` to lock in Stage {stage_idx} and reveal the next stage.",
    ]
    (workspace / "STAGE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def init_run(task_id: str, lang: str, solver_id: str, *, force: bool = False) -> Path:
    if task_id not in TASKS:
        raise SystemExit(f"Unknown task {task_id}")
    if lang not in ("b", "ts"):
        raise SystemExit(f"Unknown lang {lang}")
    run_id = f"{task_id}__{lang}__{solver_id}"
    workspace = WORKSPACES_DIR / run_id
    if workspace.exists():
        if not force:
            raise SystemExit(f"Workspace already exists: {workspace} (pass --force to recreate)")
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    task = TASKS[task_id]
    if lang == "b":
        (workspace / "solution.bee").write_text("", encoding="utf-8")
        guide_src = STUDY_DIR / "B_WEB_GUIDE.md"
        files_hint = "`solution.bee` (starts empty)"
    else:
        (workspace / "index.html").write_text("", encoding="utf-8")
        (workspace / "styles.css").write_text("", encoding="utf-8")
        (workspace / "app.ts").write_text("", encoding="utf-8")
        guide_src = STUDY_DIR / "TS_WEB_GUIDE.md"
        files_hint = "`index.html`, `styles.css`, and `app.ts` (all start empty)"

    shutil.copy2(guide_src, workspace / "GUIDE.md")
    _write_stage_md(workspace, task, 0)

    readme = f"""# Study D Workspace — {task.title} ({lang.upper()})

- Read `GUIDE.md` for language/stack conventions.
- Read `STAGE.md` for the current stage specification.
- Edit {files_hint}.
- Run `./submit` to compile, bundle, and run the public headless Chromium checks (max {MAX_ROUNDS} rounds per stage).
- Run `./advance` once Stage passes (or rounds are exhausted) to grade hidden tests and unlock the next stage.
- Do **not** inspect files outside this workspace.
"""
    (workspace / "README.md").write_text(readme, encoding="utf-8")

    # Executable submit and advance wrappers
    for cmd_name in ("submit", "advance"):
        script = workspace / cmd_name
        script.write_text(
            f"#!/usr/bin/env bash\nset -euo pipefail\nexec python3 {STUDY_DIR / 'harness.py'} {cmd_name} --run-id {run_id}\n",
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    log_data = {
        "run_id": run_id,
        "task_id": task_id,
        "lang": lang,
        "solver_id": solver_id,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "current_stage": 0,
        "completed": False,
        "guide_tokens": count_o200k_tokens(guide_src.read_text(encoding="utf-8")),
        "stages": {
            str(i): {
                "rounds": [],
                "submitted": False,
                "advanced": False,
                "public_passed": 0,
                "public_total": len(task.stages[i].public_checks),
                "hidden_passed": 0,
                "hidden_total": len(task.stages[i].hidden_checks),
                "final_build_ok": False,
                "final_tokens": 0,
                "final_per_file_tokens": {},
                "purity_violations": [],
            }
            for i in range(len(task.stages))
        },
    }
    _save_log(run_id, log_data)
    return workspace


def cmd_submit(run_id: str) -> int:
    log = _load_log(run_id)
    if log["completed"]:
        print("Run already completed all stages.")
        return 0
    stage_idx = log["current_stage"]
    skey = str(stage_idx)
    srec = log["stages"][skey]
    if len(srec["rounds"]) >= MAX_ROUNDS:
        print(f"Stage {stage_idx}: already used all {MAX_ROUNDS}/{MAX_ROUNDS} submit rounds. Run ./advance now.")
        return 1

    workspace = WORKSPACES_DIR / run_id
    lang = log["lang"]
    task = TASKS[log["task_id"]]
    spec = task.stages[stage_idx]

    src_text, per_file = collect_source_text(workspace, lang)
    round_tokens = sum(per_file.values())
    purity = check_b_purity(workspace) if lang == "b" else []

    ok, build_msg, html_path = build_app(workspace, lang)
    pub_results: list[dict[str, Any]] = []
    if ok and html_path is not None:
        pub_results = run_playwright_checks(html_path, spec.public_checks)
    else:
        pub_results = [{"name": n, "passed": False, "error": "build failed"} for n, _ in spec.public_checks]

    round_num = len(srec["rounds"]) + 1
    pub_passed = sum(1 for r in pub_results if r["passed"])
    srec["rounds"].append({
        "round": round_num,
        "build_ok": ok,
        "build_message": build_msg[:500],
        "tokens": round_tokens,
        "per_file_tokens": per_file,
        "public_passed": pub_passed,
        "public_total": len(pub_results),
        "public_results": pub_results,
    })
    srec["submitted"] = True
    srec["final_build_ok"] = ok
    srec["final_tokens"] = round_tokens
    srec["final_per_file_tokens"] = per_file
    srec["purity_violations"] = purity

    # Snapshot last submitted bundle and source files for advance grading & replay
    snap_dir = RUNS_DIR / "snapshots" / run_id / f"stage_{stage_idx}"
    src_snap = snap_dir / "src"
    if src_snap.exists():
        shutil.rmtree(src_snap)
    src_snap.mkdir(parents=True, exist_ok=True)
    bundle_path = snap_dir / "bundle.html"
    if ok and html_path is not None and html_path.exists():
        shutil.copy2(html_path, bundle_path)
    elif bundle_path.exists():
        bundle_path.unlink()
    if lang == "b":
        for bee in workspace.glob("*.bee"):
            shutil.copy2(bee, src_snap / bee.name)
    else:
        for fn in ("index.html", "styles.css", "app.ts"):
            if (workspace / fn).exists():
                shutil.copy2(workspace / fn, src_snap / fn)

    _save_log(run_id, log)

    print(f"[Stage {stage_idx} | Round {round_num}/{MAX_ROUNDS}] build={'OK' if ok else 'FAIL'} | tokens={round_tokens} | public={pub_passed}/{len(pub_results)}")
    if not ok:
        print(f"BUILD ERROR:\n{build_msg}")
        return 1
    for r in pub_results:
        status = "PASS" if r["passed"] else f"FAIL ({r['error']})"
        print(f"  public/{r['name']}: {status}")
    if pub_passed == len(pub_results):
        print(f"All public checks passed! Run ./advance to lock in Stage {stage_idx}.")
        return 0
    return 1


def cmd_advance(run_id: str) -> int:
    log = _load_log(run_id)
    if log["completed"]:
        print("All stages already completed.")
        return 0
    stage_idx = log["current_stage"]
    skey = str(stage_idx)
    srec = log["stages"][skey]
    if not srec["submitted"]:
        print(f"Stage {stage_idx}: run ./submit at least once before ./advance.")
        return 1

    task = TASKS[log["task_id"]]
    spec = task.stages[stage_idx]
    snap_html = RUNS_DIR / "snapshots" / run_id / f"stage_{stage_idx}" / "bundle.html"

    if srec["final_build_ok"] and snap_html.exists():
        combined = run_playwright_checks(snap_html, spec.public_checks + spec.hidden_checks)
        n_pub = len(spec.public_checks)
        pub_res = combined[:n_pub]
        hid_res = combined[n_pub:]
    else:
        pub_res = [{"name": n, "passed": False, "error": "build failed"} for n, _ in spec.public_checks]
        hid_res = [{"name": n, "passed": False, "error": "build failed"} for n, _ in spec.hidden_checks]

    srec["advanced"] = True
    srec["public_passed"] = sum(1 for r in pub_res if r["passed"])
    srec["hidden_passed"] = sum(1 for r in hid_res if r["passed"])
    srec["public_final_results"] = pub_res
    srec["hidden_final_results"] = hid_res

    next_stage = stage_idx + 1
    workspace = WORKSPACES_DIR / run_id
    if next_stage < len(task.stages):
        log["current_stage"] = next_stage
        _write_stage_md(workspace, task, next_stage)
        _save_log(run_id, log)
        print(f"Stage {stage_idx} locked in. Unlocked Stage {next_stage} — read STAGE.md to continue.")
    else:
        log["completed"] = True
        log["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _save_log(run_id, log)
        (workspace / "STAGE.md").write_text("# Completed!\n\nAll 6 stages (0..5) have been completed and graded.\n", encoding="utf-8")
        print("All 6 stages completed! You may now report completion.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--task", required=True, choices=sorted(TASKS.keys()))
    p_init.add_argument("--lang", required=True, choices=("b", "ts"))
    p_init.add_argument("--solver", required=True)
    p_init.add_argument("--force", action="store_true")

    p_sub = sub.add_parser("submit")
    p_sub.add_argument("--run-id", required=True)

    p_adv = sub.add_parser("advance")
    p_adv.add_argument("--run-id", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "init":
        ws = init_run(args.task, args.lang, args.solver, force=args.force)
        print(ws)
        return 0
    if args.cmd == "submit":
        return cmd_submit(args.run_id)
    if args.cmd == "advance":
        return cmd_advance(args.run_id)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
