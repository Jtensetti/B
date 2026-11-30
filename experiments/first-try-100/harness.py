#!/usr/bin/env python3
"""Study E Harness: Blind First-Try Compilation, Behavioral Correctness & Token Accounting.

Grades Attempt #1 ONLY (no compile-repair retries) across:
  - B 0.37: all 100 tasks (A/B via standalone Go `bvm build`, C via `b build --strict --target web` + Chromium, D via `b check --strict` + `b run` / adapter link)
  - Matched 20-task cross-language comparison (A01..A05, B01..B05, C01..C05, D01..D05):
    - `b`  (20 tasks)
    - `py` (15 CLI tasks A/B/D)
    - `ts` (20 tasks: 15 Node/TS + 5 TS+HTML+CSS in Chromium)
    - `go` (15 CLI tasks A/B/D)
    - `rs` (15 CLI tasks A/B/D)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
STUDY_DIR = Path(__file__).resolve().parent
SUBMISSIONS_DIR = STUDY_DIR / "submissions"
TOOLS_DIR = ROOT / "experiments" / "sibling-study" / "tools"
TSC_BIN = TOOLS_DIR / "node_modules" / ".bin" / "tsc"
CHROME_BIN = Path("/usr/bin/google-chrome")

sys.path.insert(0, str(ROOT))
from b_lang import native  # noqa: E402
from b_lang.immortal import compile_adapter_bir, run_capsule, seal_program  # noqa: E402
from tasks import TASKS, TASKS_BY_ID, TaskSpec  # noqa: E402


def count_o200k_tokens(text: str) -> int:
    proc = subprocess.run(
        [
            "node", "-e",
            "const fs=require('fs');const {encode}=require('gpt-tokenizer');"
            "const s=fs.readFileSync(0,'utf8');process.stdout.write(String(encode(s).length));",
        ],
        input=text,
        cwd=str(TOOLS_DIR),
        capture_output=True,
        text=True,
        check=True,
    )
    return int(proc.stdout.strip())


def run_web_checks(html_path: Path, checks: tuple[dict[str, Any], ...]) -> tuple[bool, str]:
    from playwright.sync_api import sync_playwright
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(CHROME_BIN), headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page()
            page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.goto(html_path.as_uri(), wait_until="load")
            for chk in checks:
                t = chk["type"]
                if t == "metric":
                    lbl = chk["label"]
                    exp = str(chk["expected"])
                    loc = page.locator(f'[data-metric-label="{lbl}"] .b-metric-value')
                    if loc.count() == 0:
                        return False, f"Missing metric '{lbl}'"
                    got = loc.first.inner_text().strip()
                    if got != exp:
                        return False, f"Metric '{lbl}': expected {exp!r}, got {got!r}"
                elif t == "click":
                    page.get_by_role("button", name=chk["button"], exact=True).click()
                elif t == "fill":
                    page.get_by_label(chk["label"]).fill(str(chk["value"]))
                elif t == "select":
                    page.get_by_label(chk["label"]).select_option(str(chk["value"]))
                elif t == "toggle":
                    cb = page.get_by_label(chk["label"])
                    if chk["checked"]:
                        cb.check()
                    else:
                        cb.uncheck()
                elif t == "contains_text":
                    body = page.locator("body").inner_text()
                    if chk["expected"] not in body:
                        return False, f"Missing text {chk['expected']!r} in page"
                elif t == "svg_rect_count":
                    lbl = chk["label"]
                    exp = int(chk["expected"])
                    cnt = page.locator(f'svg[aria-label="{lbl}"] rect').count()
                    if cnt != exp:
                        return False, f"SVG '{lbl}' rects: expected {exp}, got {cnt}"
            if errors:
                return False, "; ".join(errors)
            return True, ""
        except Exception as exc:
            return False, f"Playwright error: {exc}"
        finally:
            browser.close()


def _normalize_stdout(s: str) -> list[str]:
    return [line.strip() for line in s.strip().splitlines()] if s.strip() else []


_WHOLE_FLOAT_RE = re.compile(r"^-?\d+\.0$")


def _outputs_match(got: str, expected: str) -> bool:
    g_lines = _normalize_stdout(got)
    e_lines = _normalize_stdout(expected)
    if len(g_lines) != len(e_lines):
        return False
    for g, e in zip(g_lines, e_lines):
        if g == e:
            continue
        # Allow whole-number float print convention (e.g. Go/JS/Rust `20` vs B/Python `20.0`),
        # while still strictly failing binary float drift like `0.30000000000000004` vs `0.3`.
        if _WHOLE_FLOAT_RE.match(e) and g == e[:-2]:
            continue
        return False
    return True


def grade_b(task: TaskSpec, sub_dir: Path, bvm: str) -> dict[str, Any]:
    src_file = sub_dir / "solution.bee"
    if not src_file.is_file():
        return {"compile_ok": False, "behavior_ok": False, "tokens": 0, "compile_error": "missing solution.bee", "behavior_error": ""}
    src_text = src_file.read_text(encoding="utf-8")
    tokens = count_o200k_tokens(src_text)

    with tempfile.TemporaryDirectory(prefix=f"studye_b_{task.tid}_") as td:
        tdir = Path(td)
        if task.domain in ("A", "B"):
            exe = tdir / "app"
            comp = subprocess.run([bvm, "build", str(src_file), "-o", str(exe)], capture_output=True, text=True)
            if comp.returncode != 0:
                return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                        "compile_error": (comp.stderr or comp.stdout).strip()[:300], "behavior_error": ""}
            run = subprocess.run([str(exe)], input=task.stdin_text, capture_output=True, text=True)
            ok = run.returncode == 0 and _outputs_match(run.stdout, task.expected_stdout)
            return {
                "compile_ok": True, "behavior_ok": ok, "tokens": tokens,
                "compile_error": "",
                "behavior_error": "" if ok else f"expected {task.expected_stdout!r}, got {run.stdout!r} ({run.stderr.strip()})",
            }
        if task.domain == "C":
            out_html = tdir / "index.html"
            comp = subprocess.run(
                [sys.executable, "-m", "b_lang.cli", "build", str(src_file), "--strict", "--target", "web", "-o", str(out_html)],
                cwd=str(ROOT), capture_output=True, text=True,
            )
            if comp.returncode != 0:
                return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                        "compile_error": (comp.stderr or comp.stdout).strip()[:300], "behavior_error": ""}
            ok, err = run_web_checks(out_html, task.web_checks)
            return {"compile_ok": True, "behavior_ok": ok, "tokens": tokens, "compile_error": "", "behavior_error": err}
        # Domain D: either compatibility adapter or foreign interop
        if task.upstream_lib_src:
            up_src = tdir / "upstream.bee"
            up_src.write_text(task.upstream_lib_src, encoding="utf-8")
            up_bir = tdir / "upstream.bir"
            subprocess.run([bvm, "build", str(up_src), "--target", "bir", "-o", str(up_bir)], check=True, capture_output=True)
            adapted = tdir / "adapted.bir"
            try:
                compile_adapter_bir(src_file, up_bir, adapted, upstream_alias="upstream")
            except Exception as exc:
                return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                        "compile_error": str(exc)[:300], "behavior_error": ""}
            client_src = tdir / "client.bee"
            client_src.write_text(task.adapter_client_src, encoding="utf-8")
            assert task.adapter_binding is not None
            lib_alias, _ = task.adapter_binding[1].split(".", 1)
            (tdir / "b.toml").write_text(
                f'[language]\nedition = "0.33"\n[libraries]\n{lib_alias} = "adapted.bir"\n'
                f'[bindings]\n{task.adapter_binding[0]} = "{task.adapter_binding[1]}"\n',
                encoding="utf-8",
            )
            cap = tdir / "app.bcapsule.json"
            try:
                seal_program(client_src, cap)
            except Exception as exc:
                return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                        "compile_error": str(exc)[:300], "behavior_error": ""}
            rc, out, err = run_capsule(cap)
            ok = rc == 0 and _outputs_match(out, task.expected_stdout)
            return {
                "compile_ok": True, "behavior_ok": ok, "tokens": tokens,
                "compile_error": "",
                "behavior_error": "" if ok else f"expected {task.expected_stdout!r}, got {out!r} ({err.strip()})",
            }
        chk = subprocess.run(
            [sys.executable, "-m", "b_lang.cli", "check", str(src_file), "--strict"],
            cwd=str(ROOT), capture_output=True, text=True,
        )
        if chk.returncode != 0:
            return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                    "compile_error": (chk.stderr or chk.stdout).strip()[:300], "behavior_error": ""}
        run = subprocess.run(
            [sys.executable, "-m", "b_lang.cli", "run", str(src_file)],
            cwd=str(ROOT), input=task.stdin_text, capture_output=True, text=True,
        )
        ok = run.returncode == 0 and _outputs_match(run.stdout, task.expected_stdout)
        return {
            "compile_ok": True, "behavior_ok": ok, "tokens": tokens,
            "compile_error": "",
            "behavior_error": "" if ok else f"expected {task.expected_stdout!r}, got {run.stdout!r} ({run.stderr.strip()})",
        }


def grade_py(task: TaskSpec, sub_dir: Path) -> dict[str, Any]:
    src_file = sub_dir / "solution.py"
    if not src_file.is_file():
        return {"compile_ok": False, "behavior_ok": False, "tokens": 0, "compile_error": "missing solution.py", "behavior_error": ""}
    txt = src_file.read_text(encoding="utf-8")
    tokens = count_o200k_tokens(txt)
    chk = subprocess.run([sys.executable, "-m", "py_compile", str(src_file)], capture_output=True, text=True)
    if chk.returncode != 0:
        return {"compile_ok": False, "behavior_ok": False, "tokens": tokens, "compile_error": chk.stderr[:300], "behavior_error": ""}
    run = subprocess.run([sys.executable, str(src_file)], input=task.stdin_text, capture_output=True, text=True)
    ok = run.returncode == 0 and _outputs_match(run.stdout, task.expected_stdout)
    return {"compile_ok": True, "behavior_ok": ok, "tokens": tokens, "compile_error": "",
            "behavior_error": "" if ok else f"expected {task.expected_stdout!r}, got {run.stdout!r} ({run.stderr.strip()})"}


def grade_ts(task: TaskSpec, sub_dir: Path) -> dict[str, Any]:
    if task.domain == "C":
        files = [sub_dir / n for n in ("index.html", "styles.css", "app.ts")]
        if not all(f.is_file() for f in files):
            return {"compile_ok": False, "behavior_ok": False, "tokens": 0, "compile_error": "missing web files", "behavior_error": ""}
        tokens = sum(count_o200k_tokens(f.read_text(encoding="utf-8")) for f in files)
        with tempfile.TemporaryDirectory(prefix=f"studye_ts_{task.tid}_") as td:
            tdir = Path(td)
            comp = subprocess.run(
                [str(TSC_BIN), "--strict", "--target", "ES2022", "--lib", "ES2022,DOM",
                 "--outDir", str(tdir), str(sub_dir / "app.ts")],
                capture_output=True, text=True,
            )
            if comp.returncode != 0:
                return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                        "compile_error": (comp.stdout + comp.stderr).strip()[:300], "behavior_error": ""}
            js_code = (tdir / "app.js").read_text(encoding="utf-8")
            css_code = (sub_dir / "styles.css").read_text(encoding="utf-8")
            html_code = (sub_dir / "index.html").read_text(encoding="utf-8")
            bundle = re.sub(r'<link[^>]+styles\.css[^>]*>', f"<style>\n{css_code}\n</style>", html_code)
            bundle = re.sub(r'<script[^>]+app\.js[^>]*></script>', f"<script>\n{js_code}\n</script>", bundle)
            if "<style>" not in bundle:
                bundle = bundle.replace("</head>", f"<style>\n{css_code}\n</style></head>")
            if "<script>" not in bundle:
                bundle = bundle.replace("</body>", f"<script>\n{js_code}\n</script></body>")
            out_html = tdir / "bundle.html"
            out_html.write_text(bundle, encoding="utf-8")
            ok, err = run_web_checks(out_html, task.web_checks)
            return {"compile_ok": True, "behavior_ok": ok, "tokens": tokens, "compile_error": "", "behavior_error": err}
    src_file = sub_dir / "solution.ts"
    if not src_file.is_file():
        return {"compile_ok": False, "behavior_ok": False, "tokens": 0, "compile_error": "missing solution.ts", "behavior_error": ""}
    tokens = count_o200k_tokens(src_file.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix=f"studye_ts_{task.tid}_") as td:
        tdir = Path(td)
        comp = subprocess.run(
            [str(TSC_BIN), "--strict", "--esModuleInterop", "--target", "ES2022", "--module", "commonjs",
             "--types", "node", "--typeRoots", str(TOOLS_DIR / "node_modules" / "@types"),
             "--outDir", str(tdir), str(src_file)],
            capture_output=True, text=True,
        )
        if comp.returncode != 0:
            comp2 = subprocess.run(
                [str(TSC_BIN), "--strict", "--esModuleInterop", "--target", "ES2022", "--module", "commonjs",
                 "--outDir", str(tdir), str(src_file)],
                capture_output=True, text=True,
            )
            if comp2.returncode != 0:
                return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                        "compile_error": (comp2.stdout + comp2.stderr).strip()[:300], "behavior_error": ""}
        run = subprocess.run(["node", str(tdir / "solution.js")], input=task.stdin_text, capture_output=True, text=True)
        ok = run.returncode == 0 and _outputs_match(run.stdout, task.expected_stdout)
        return {"compile_ok": True, "behavior_ok": ok, "tokens": tokens, "compile_error": "",
                "behavior_error": "" if ok else f"expected {task.expected_stdout!r}, got {run.stdout!r} ({run.stderr.strip()})"}


def grade_go(task: TaskSpec, sub_dir: Path) -> dict[str, Any]:
    src_file = sub_dir / "main.go"
    if not src_file.is_file():
        return {"compile_ok": False, "behavior_ok": False, "tokens": 0, "compile_error": "missing main.go", "behavior_error": ""}
    tokens = count_o200k_tokens(src_file.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix=f"studye_go_{task.tid}_") as td:
        tdir = Path(td)
        exe = tdir / "app"
        comp = subprocess.run(["go", "build", "-o", str(exe), str(src_file)], capture_output=True, text=True)
        if comp.returncode != 0:
            return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                    "compile_error": (comp.stderr or comp.stdout).strip()[:300], "behavior_error": ""}
        run = subprocess.run([str(exe)], input=task.stdin_text, capture_output=True, text=True)
        ok = run.returncode == 0 and _outputs_match(run.stdout, task.expected_stdout)
        return {"compile_ok": True, "behavior_ok": ok, "tokens": tokens, "compile_error": "",
                "behavior_error": "" if ok else f"expected {task.expected_stdout!r}, got {run.stdout!r} ({run.stderr.strip()})"}


def grade_rs(task: TaskSpec, sub_dir: Path) -> dict[str, Any]:
    src_file = sub_dir / "main.rs"
    if not src_file.is_file():
        return {"compile_ok": False, "behavior_ok": False, "tokens": 0, "compile_error": "missing main.rs", "behavior_error": ""}
    tokens = count_o200k_tokens(src_file.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix=f"studye_rs_{task.tid}_") as td:
        tdir = Path(td)
        exe = tdir / "app"
        comp = subprocess.run(["rustc", "--edition=2021", str(src_file), "-o", str(exe)], capture_output=True, text=True)
        if comp.returncode != 0:
            return {"compile_ok": False, "behavior_ok": False, "tokens": tokens,
                    "compile_error": (comp.stderr or comp.stdout).strip()[:300], "behavior_error": ""}
        run = subprocess.run([str(exe)], input=task.stdin_text, capture_output=True, text=True)
        ok = run.returncode == 0 and _outputs_match(run.stdout, task.expected_stdout)
        return {"compile_ok": True, "behavior_ok": ok, "tokens": tokens, "compile_error": "",
                "behavior_error": "" if ok else f"expected {task.expected_stdout!r}, got {run.stdout!r} ({run.stderr.strip()})"}


def main() -> int:
    bvm = native.engine()
    b_rows = []
    for task in TASKS:
        res = grade_b(task, SUBMISSIONS_DIR / "b" / task.tid, bvm)
        b_rows.append({"tid": task.tid, "domain": task.domain, "matched": task.matched, **res})

    matched_tasks = [t for t in TASKS if t.matched]
    matched_cli_tasks = [t for t in matched_tasks if t.domain != "C"]
    matched_web_tasks = [t for t in matched_tasks if t.domain == "C"]

    baselines: dict[str, list[dict[str, Any]]] = {"b": [r for r in b_rows if r["matched"]], "py": [], "ts": [], "go": [], "rs": []}
    for task in matched_cli_tasks:
        baselines["py"].append({"tid": task.tid, "domain": task.domain, **grade_py(task, SUBMISSIONS_DIR / "py" / task.tid)})
        baselines["go"].append({"tid": task.tid, "domain": task.domain, **grade_go(task, SUBMISSIONS_DIR / "go" / task.tid)})
        baselines["rs"].append({"tid": task.tid, "domain": task.domain, **grade_rs(task, SUBMISSIONS_DIR / "rs" / task.tid)})
    for task in matched_tasks:
        baselines["ts"].append({"tid": task.tid, "domain": task.domain, **grade_ts(task, SUBMISSIONS_DIR / "ts" / task.tid)})

    def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        comp = sum(1 for r in rows if r["compile_ok"])
        beh = sum(1 for r in rows if r["behavior_ok"])
        tok = sum(r["tokens"] for r in rows)
        return {
            "tasks": n,
            "first_try_compile_ok": comp,
            "first_try_compile_rate": round(comp / n, 4) if n else 0.0,
            "first_try_behavior_ok": beh,
            "first_try_behavior_rate": round(beh / n, 4) if n else 0.0,
            "remaining_errors": n - beh,
            "total_tokens": tok,
            "mean_tokens": round(tok / n, 1) if n else 0.0,
        }

    b_by_domain = {d: summarize([r for r in b_rows if r["domain"] == d]) for d in ("A", "B", "C", "D")}
    cli_ids = {t.tid for t in matched_cli_tasks}
    web_ids = {t.tid for t in matched_web_tasks}

    report = {
        "study": "Study E — 100-Task Blind First-Try Compilation, Correctness & Token Study (B Tools 0.37.0)",
        "b_100": summarize(b_rows),
        "b_by_domain": b_by_domain,
        "matched_15_cli": {
            "b": summarize([r for r in baselines["b"] if r["tid"] in cli_ids]),
            "py": summarize(baselines["py"]),
            "ts": summarize([r for r in baselines["ts"] if r["tid"] in cli_ids]),
            "go": summarize(baselines["go"]),
            "rs": summarize(baselines["rs"]),
        },
        "matched_5_web": {
            "b": summarize([r for r in baselines["b"] if r["tid"] in web_ids]),
            "ts_html_css": summarize([r for r in baselines["ts"] if r["tid"] in web_ids]),
        },
        "matched_20_full": {
            "b": summarize(baselines["b"]),
            "ts": summarize(baselines["ts"]),
        },
        "b_details": b_rows,
        "baseline_details": baselines,
    }
    (STUDY_DIR / "results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    b100 = report["b_100"]
    md = [
        "# Study E Results: 100-Task Blind First-Try Benchmark (B Tools 0.37.0)",
        "",
        "Strict **1-shot blind first-try** evaluation (solvers write Attempt #1 without running any compiler or viewing hidden tests).",
        "",
        "## Headline: B 0.37 Across All 100 Tasks",
        "",
        "| Domain | Tasks | First-Try Compile OK | First-Try Behavior OK | Remaining Errors | Total `o200k_base` Tokens | Mean Tokens |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    labels = {
        "A": "A: Standalone `bvm` Logic / Enums / Records / Contracts",
        "B": "B: Physical Units & Exact Decimal Money (`bvm`)",
        "C": "C: Interactive Web UI / WCAG AA / SVG (Chromium)",
        "D": "D: Cross-Ecosystem Libraries & Compatibility Adapters",
    }
    for d in ("A", "B", "C", "D"):
        s = b_by_domain[d]
        md.append(
            f"| {labels[d]} | {s['tasks']} | **{s['first_try_compile_ok']}/{s['tasks']} ({s['first_try_compile_rate']*100:.1f}%)** | "
            f"**{s['first_try_behavior_ok']}/{s['tasks']} ({s['first_try_behavior_rate']*100:.1f}%)** | {s['remaining_errors']} | "
            f"{s['total_tokens']:,} | {s['mean_tokens']} |"
        )
    md.append(
        f"| **TOTAL (All 100 Tasks)** | **{b100['tasks']}** | **{b100['first_try_compile_ok']}/{b100['tasks']} ({b100['first_try_compile_rate']*100:.1f}%)** | "
        f"**{b100['first_try_behavior_ok']}/{b100['tasks']} ({b100['first_try_behavior_rate']*100:.1f}%)** | **{b100['remaining_errors']}** | "
        f"**{b100['total_tokens']:,}** | **{b100['mean_tokens']}** |"
    )

    md.extend([
        "",
        "## Matched Cross-Language Comparison (15 CLI Tasks: A01–A05, B01–B05, D01–D05)",
        "",
        "| Language | First-Try Compile OK | First-Try Behavior OK | Remaining Errors | Total `o200k_base` Tokens | Ratio vs B |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    b_cli_tok = max(1, report["matched_15_cli"]["b"]["total_tokens"])
    for key, name in (("b", "**B 0.37**"), ("py", "Typed Python"), ("ts", "TypeScript (`tsc --strict`)"), ("go", "Go (`go build`)"), ("rs", "Rust (`rustc`)")):
        s = report["matched_15_cli"][key]
        ratio = f"{s['total_tokens']/b_cli_tok:.2f}×"
        md.append(
            f"| {name} | {s['first_try_compile_ok']}/{s['tasks']} ({s['first_try_compile_rate']*100:.1f}%) | "
            f"{s['first_try_behavior_ok']}/{s['tasks']} ({s['first_try_behavior_rate']*100:.1f}%) | {s['remaining_errors']} | "
            f"{s['total_tokens']:,} | {ratio} |"
        )

    md.extend([
        "",
        "## Matched Interactive Web Comparison (5 Chromium Tasks: C01–C05)",
        "",
        "| Stack | First-Try Compile OK | First-Try Behavior OK | Remaining Errors | Total `o200k_base` Tokens | Ratio vs B |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    b_web_tok = max(1, report["matched_5_web"]["b"]["total_tokens"])
    for key, name in (("b", "**B 0.37 (`--target web`)**"), ("ts_html_css", "TypeScript (`tsc --strict`) + HTML + CSS")):
        s = report["matched_5_web"][key]
        ratio = f"{s['total_tokens']/b_web_tok:.2f}×"
        md.append(
            f"| {name} | {s['first_try_compile_ok']}/{s['tasks']} ({s['first_try_compile_rate']*100:.1f}%) | "
            f"{s['first_try_behavior_ok']}/{s['tasks']} ({s['first_try_behavior_rate']*100:.1f}%) | {s['remaining_errors']} | "
            f"{s['total_tokens']:,} | {ratio} |"
        )

    fails = [r for r in b_rows if not r["compile_ok"] or not r["behavior_ok"]]
    if fails:
        md.extend(["", "## B 0.37 Non-Passing Details", ""])
        for r in fails:
            md.append(f"- `{r['tid']}`: compile_ok={r['compile_ok']} ({r['compile_error']}), behavior_ok={r['behavior_ok']} ({r['behavior_error']})")

    (STUDY_DIR / "README.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print(f"B 0.37 (100 tasks): compile={b100['first_try_compile_ok']}/100 ({b100['first_try_compile_rate']*100:.1f}%), "
          f"behavior={b100['first_try_behavior_ok']}/100 ({b100['first_try_behavior_rate']*100:.1f}%), tokens={b100['total_tokens']}")
    for k, s in report["matched_15_cli"].items():
        print(f"  CLI-15 {k:3s}: compile={s['first_try_compile_ok']}/{s['tasks']} beh={s['first_try_behavior_ok']}/{s['tasks']} tokens={s['total_tokens']}")
    for k, s in report["matched_5_web"].items():
        print(f"  WEB-5  {k:12s}: compile={s['first_try_compile_ok']}/{s['tasks']} beh={s['first_try_behavior_ok']}/{s['tasks']} tokens={s['total_tokens']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
