#!/usr/bin/env python3
"""Study C: Visual & Interactive False Friends — B 0.21 vs strict TypeScript + HTML + CSS.

Runs real static checkers only (never executes target programs):
  - B 0.21: `b check --strict`
  - TypeScript + HTML + CSS: `tsc --strict --noEmit --noImplicitReturns --noFallthroughCasesInSwitch`
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STUDY_DIR = Path(__file__).resolve().parent
TSC_BIN = ROOT / "experiments" / "sibling-study" / "tools" / "node_modules" / ".bin" / "tsc"


@dataclass(frozen=True)
class Case:
    cid: str
    category: str
    is_fault: bool
    title: str
    b_src: str
    html_src: str
    css_src: str
    ts_src: str


BASE_HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8" /><title>Case</title><link rel="stylesheet" href="styles.css" /></head>
<body><div id="app"></div><script src="app.js"></script></body>
</html>
"""

BASE_TS = """const root = document.getElementById("app")!;
root.innerHTML = `<div class="card"><p>Status ready</p></div>`;
"""


CASES: list[Case] = [
    # -----------------------------------------------------------------------
    # 1. low_contrast (5 faults + 1 control)
    # -----------------------------------------------------------------------
    Case(
        "C01", "low_contrast", True, "Low contrast card text (#94a3b8 on #ffffff, 2.56:1)",
        b_src="""
style Card { bg: hex("#ffffff"), color: hex("#94a3b8"), padding: 16 as px }
view app() = page(title: "Card", [card(style: Card, [text("Muted status")])])
""",
        html_src=BASE_HTML,
        css_src=".card { background-color: #ffffff; color: #94a3b8; padding: 16px; }\n",
        ts_src=BASE_TS,
    ),
    Case(
        "C02", "low_contrast", True, "Low contrast primary button (#60a5fa on #2563eb, 1.98:1)",
        b_src="""
state { n: Int = 0 }
action inc() { n = n + 1 }
style BadBtn { bg: hex("#2563eb"), color: hex("#60a5fa"), padding: 10 as px }
view app() = page(title: "Btn", [button("Submit", on_click: inc, style: BadBtn)])
""",
        html_src="""<!doctype html><html><body><button id="go" class="btn">Submit</button></body></html>""",
        css_src=".btn { background-color: #2563eb; color: #60a5fa; padding: 10px; }\n",
        ts_src="""let n = 0;
const btn = document.getElementById("go") as HTMLButtonElement | null;
btn?.addEventListener("click", () => { n += 1; });
""",
    ),
    Case(
        "C03", "low_contrast", True, "Low contrast status badge (#fde047 on #fefce8, 1.29:1)",
        b_src="""
style WarnBadge { bg: hex("#fefce8"), color: hex("#fde047"), radius: 999 as px }
view app() = page(title: "Badge", [badge("Warning", style: WarnBadge)])
""",
        html_src="""<!doctype html><html><body><span class="badge">Warning</span></body></html>""",
        css_src=".badge { background-color: #fefce8; color: #fde047; border-radius: 999px; }\n",
        ts_src=BASE_TS,
    ),
    Case(
        "C04", "low_contrast", True, "Low contrast introduced via style inheritance (DarkCard -> Child)",
        b_src="""
style DarkCard { bg: hex("#0f172a"), color: hex("#f8fafc"), padding: 16 as px }
style DimChild extends DarkCard { color: hex("#334155") }
view app() = page(title: "Inherit", [card(style: DimChild, [text("Details")])])
""",
        html_src=BASE_HTML,
        css_src=".dark-card { background-color: #0f172a; color: #f8fafc; padding: 16px; }\n.dim-child { color: #334155; }\n",
        ts_src="""const root = document.getElementById("app")!;
root.innerHTML = `<div class="dark-card dim-child">Details</div>`;
""",
    ),
    Case(
        "C05", "low_contrast", True, "Dark text placed on inherited dark container background",
        b_src="""
style DarkPage { bg: hex("#0f172a"), color: hex("#f8fafc") }
style DarkText { color: hex("#1e293b") }
view app() = page(title: "Dark", style: DarkPage, [text("Unreadable", style: DarkText)])
""",
        html_src=BASE_HTML,
        css_src=".dark-page { background-color: #0f172a; color: #f8fafc; }\n.dark-text { color: #1e293b; }\n",
        ts_src="""const root = document.getElementById("app")!;
root.innerHTML = `<div class="dark-page"><p class="dark-text">Unreadable</p></div>`;
""",
    ),
    Case(
        "C_CTRL", "low_contrast", False, "Clean control: high-contrast dark & light cards (WCAG AAA)",
        b_src="""
style DarkCard { bg: hex("#0f172a"), color: hex("#f8fafc"), padding: 16 as px }
style SubText { color: hex("#cbd5e1") }
view app() = page(title: "OK", [card(style: DarkCard, [text("Readable", style: SubText)])])
""",
        html_src=BASE_HTML,
        css_src=".dark-card { background-color: #0f172a; color: #f8fafc; padding: 16px; }\n.sub { color: #cbd5e1; }\n",
        ts_src="""const root = document.getElementById("app")!;
root.innerHTML = `<div class="dark-card"><p class="sub">Readable</p></div>`;
""",
    ),

    # -----------------------------------------------------------------------
    # 2. mixed_layout_units (5 faults + 1 control)
    # -----------------------------------------------------------------------
    Case(
        "U01", "mixed_layout_units", True, "Adding px and rem lengths",
        b_src="""
let total = (16 as px) + (2 as rem)
style Box { padding: total }
view app() = page(title: "U", [box(style: Box, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".box { padding: 16px; }\n",
        ts_src="""const px = 16;
const rem = 2;
const totalPadding = `${px + rem}px`;
document.getElementById("app")!.style.padding = totalPadding;
""",
    ),
    Case(
        "U02", "mixed_layout_units", True, "Adding px and percentage widths",
        b_src="""
let w = (200 as px) + (50 as pct)
style Panel { width: w }
view app() = page(title: "U", [box(style: Panel, [text("Panel")])])
""",
        html_src=BASE_HTML,
        css_src=".panel { width: 250px; }\n",
        ts_src="""const basePx = 200;
const pct = 50;
const widthCss = `${basePx + pct}px`;
document.getElementById("app")!.style.width = widthCss;
""",
    ),
    Case(
        "U03", "mixed_layout_units", True, "Bare unitless integer used for CSS padding",
        b_src="""
style Box { padding: 16 }
view app() = page(title: "U", [box(style: Box, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".box { padding: 16; }\n",
        ts_src="""const el = document.getElementById("app")!;
el.style.padding = "16";
""",
    ),
    Case(
        "U04", "mixed_layout_units", True, "Duration unit (ms) used as spatial width",
        b_src="""
style Box { width: 200 as ms }
view app() = page(title: "U", [box(style: Box, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".box { width: 200ms; }\n",
        ts_src="""const durationMs = 200;
document.getElementById("app")!.style.width = `${durationMs}ms`;
""",
    ),
    Case(
        "U05", "mixed_layout_units", True, "Spatial unit (px) used for transition duration",
        b_src="""
style Anim { transition: 150 as px }
view app() = page(title: "U", [box(style: Anim, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".anim { transition: all 150px ease; }\n",
        ts_src="""const stepPx = 150;
document.getElementById("app")!.style.transition = `all ${stepPx}px ease`;
""",
    ),
    Case(
        "U_CTRL", "mixed_layout_units", False, "Clean control: consistent typed px, rem, pct, and ms units",
        b_src="""
let pad = (12 as px) + (4 as px)
style Box { padding: pad, gap: 1.0 as rem, width: 100 as pct, transition: 150 as ms }
view app() = page(title: "OK", [box(style: Box, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".box { padding: 16px; gap: 1rem; width: 100%; transition: all 150ms ease; }\n",
        ts_src="""const el = document.getElementById("app")!;
el.style.padding = "16px";
""",
    ),

    # -----------------------------------------------------------------------
    # 3. invalid_layout_bounds (5 faults + 1 control)
    # -----------------------------------------------------------------------
    Case(
        "L01", "invalid_layout_bounds", True, "Negative layout width (-20px)",
        b_src="""
style Bad { width: -20 as px }
view app() = page(title: "L", [box(style: Bad, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".bad { width: -20px; }\n",
        ts_src="""document.getElementById("app")!.style.width = "-20px";\n""",
    ),
    Case(
        "L02", "invalid_layout_bounds", True, "Negative padding (-8px)",
        b_src="""
style Bad { padding: -8 as px }
view app() = page(title: "L", [box(style: Bad, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".bad { padding: -8px; }\n",
        ts_src="""document.getElementById("app")!.style.padding = "-8px";\n""",
    ),
    Case(
        "L03", "invalid_layout_bounds", True, "Zero columns in CSS grid (columns: 0)",
        b_src="""
style BadGrid { columns: 0 }
view app() = page(title: "L", [grid(style: BadGrid, [text("A"), text("B")])])
""",
        html_src=BASE_HTML,
        css_src=".bad-grid { display: grid; grid-template-columns: repeat(0, minmax(0, 1fr)); }\n",
        ts_src="""const cols = 0;
document.getElementById("app")!.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
""",
    ),
    Case(
        "L04", "invalid_layout_bounds", True, "Opacity outside valid [0.0, 1.0] range (1.5)",
        b_src="""
style BadOpacity { opacity: 1.5 }
view app() = page(title: "L", [box(style: BadOpacity, [text("Hi")])])
""",
        html_src=BASE_HTML,
        css_src=".bad-op { opacity: 1.5; }\n",
        ts_src="""document.getElementById("app")!.style.opacity = String(1.5);\n""",
    ),
    Case(
        "L05", "invalid_layout_bounds", True, "Negative SVG circle radius (r: -5)",
        b_src="""
view app() = page(title: "L", [
    svg(label: "Dot", width: 100 as px, height: 100 as px, [
        svg_circle(cx: 50, cy: 50, r: -5, fill: hex("#2563eb"))
    ])
])
""",
        html_src=BASE_HTML,
        css_src="",
        ts_src="""const r = -5;
document.getElementById("app")!.innerHTML = `<svg role="img" aria-label="Dot" width="100" height="100"><circle cx="50" cy="50" r="${r}" fill="#2563eb"/></svg>`;
""",
    ),
    Case(
        "L_CTRL", "invalid_layout_bounds", False, "Clean control: valid positive dimensions, grid columns, opacity, SVG",
        b_src="""
style GoodGrid { columns: 3, padding: 12 as px, width: 100 as pct, opacity: 0.95 }
view app() = page(title: "OK", [
    grid(style: GoodGrid, [
        svg(label: "Dot", width: 100 as px, height: 100 as px, [
            svg_circle(cx: 50, cy: 50, r: 12, fill: hex("#2563eb"))
        ])
    ])
])
""",
        html_src=BASE_HTML,
        css_src=".good { display: grid; grid-template-columns: repeat(3, 1fr); padding: 12px; width: 100%; opacity: 0.95; }\n",
        ts_src=BASE_TS,
    ),

    # -----------------------------------------------------------------------
    # 4. non_exhaustive_ui_enum (5 faults + 1 control)
    # -----------------------------------------------------------------------
    Case(
        "E01", "non_exhaustive_ui_enum", True, "Missing enum variant in status badge mapper",
        b_src="""
enum Status { Open, Investigating, Resolved }
fn status_text(s: Status) -> Text = match s {
    Status.Open => "Open",
    Status.Investigating => "Investigating"
}
view app() = page(title: "E", [badge(status_text(Status.Open))])
""",
        html_src=BASE_HTML,
        css_src="",
        ts_src="""type Status = "Open" | "Investigating" | "Resolved";
function statusText(s: Status): string {
  switch (s) {
    case "Open": return "Open";
    case "Investigating": return "Investigating";
  }
}
document.getElementById("app")!.textContent = statusText("Open");
""",
    ),
    Case(
        "E02", "non_exhaustive_ui_enum", True, "Missing enum variant in filter predicate (default fallback omitted)",
        b_src="""
enum Filter { All, Active, Archived }
fn keep(f: Filter, active: Bool) -> Bool = match f {
    Filter.All => true,
    Filter.Active => active
}
view app() = page(title: "E", [text(to_text(keep(Filter.All, true)))])
""",
        html_src=BASE_HTML,
        css_src="",
        ts_src="""type Filter = "All" | "Active" | "Archived";
function keep(f: Filter, active: boolean): boolean {
  if (f === "All") return true;
  if (f === "Active") return active;
  return false; // idiomatic TS fallback silently treats Archived as false!
}
document.getElementById("app")!.textContent = String(keep("All", true));
""",
    ),
    Case(
        "E03", "non_exhaustive_ui_enum", True, "Missing enum variant in tab panel view renderer",
        b_src="""
enum Tab { Overview, Metrics, Settings }
state { tab: Tab = Tab.Overview }
view panel(t: Tab) = match t {
    Tab.Overview => text("Overview"),
    Tab.Metrics => text("Metrics")
}
view app() = page(title: "E", [panel(tab)])
""",
        html_src=BASE_HTML,
        css_src="",
        ts_src="""type Tab = "Overview" | "Metrics" | "Settings";
const tab: Tab = "Overview";
function renderPanel(t: Tab): void {
  const el = document.getElementById("app")!;
  if (t === "Overview") el.textContent = "Overview";
  else if (t === "Metrics") el.textContent = "Metrics";
}
renderPanel(tab);
""",
    ),
    Case(
        "E04", "non_exhaustive_ui_enum", True, "Missing payload variant in async LoadState UI",
        b_src="""
enum LoadState { Loading, Ready(items: Int), Failed(err: Text) }
fn banner(s: LoadState) -> Text = match s {
    LoadState.Loading => "Loading...",
    LoadState.Ready(n) => to_text(n) + " loaded"
}
view app() = page(title: "E", [text(banner(LoadState.Loading))])
""",
        html_src=BASE_HTML,
        css_src="",
        ts_src="""type LoadState = { kind: "Loading" } | { kind: "Ready"; items: number } | { kind: "Failed"; err: string };
function banner(s: LoadState): string {
  switch (s.kind) {
    case "Loading": return "Loading...";
    case "Ready": return `${s.items} loaded`;
  }
}
document.getElementById("app")!.textContent = banner({ kind: "Loading" });
""",
    ),
    Case(
        "E05", "non_exhaustive_ui_enum", True, "Missing enum variant in severity style switcher",
        b_src="""
enum Sev { Low, Medium, Critical }
style Ok { bg: hex("#065f46"), color: hex("#ffffff") }
style Warn { bg: hex("#92400e"), color: hex("#ffffff") }
fn sev_style(s: Sev) -> Style = match s {
    Sev.Low => Ok,
    Sev.Medium => Warn
}
view app() = page(title: "E", [badge("Info", style: sev_style(Sev.Low))])
""",
        html_src=BASE_HTML,
        css_src=".ok { background: #065f46; color: #fff; } .warn { background: #92400e; color: #fff; }\n",
        ts_src="""type Sev = "Low" | "Medium" | "Critical";
const classMap: Partial<Record<Sev, string>> = { Low: "ok", Medium: "warn" };
function sevClass(s: Sev): string {
  return classMap[s] ?? "ok";
}
document.getElementById("app")!.className = sevClass("Low");
""",
    ),
    Case(
        "E_CTRL", "non_exhaustive_ui_enum", False, "Clean control: exhaustive enum match across all variants",
        b_src="""
enum Status { Open, Investigating, Resolved }
fn status_text(s: Status) -> Text = match s {
    Status.Open => "Open",
    Status.Investigating => "Investigating",
    Status.Resolved => "Resolved"
}
view app() = page(title: "OK", [badge(status_text(Status.Open))])
""",
        html_src=BASE_HTML,
        css_src="",
        ts_src="""type Status = "Open" | "Investigating" | "Resolved";
function statusText(s: Status): string {
  switch (s) {
    case "Open": return "Open";
    case "Investigating": return "Investigating";
    case "Resolved": return "Resolved";
  }
}
document.getElementById("app")!.textContent = statusText("Open");
""",
    ),

    # -----------------------------------------------------------------------
    # 5. broken_event_binding (5 faults + 1 control)
    # -----------------------------------------------------------------------
    Case(
        "B01", "broken_event_binding", True, "Text input bound to an Int-expecting action",
        b_src="""
state { q: Text = "", n: Int = 0 }
action set_n(v: Int) { n = v }
view app() = page(title: "B", [input(label: "Search", value: q, on_input: set_n)])
""",
        html_src="""<!doctype html><html><body><input id="q" aria-label="Search" /></body></html>""",
        css_src="",
        ts_src="""let n = 0;
function setN(v: number): void { n = v; }
const inp = document.getElementById("q") as HTMLInputElement;
inp.addEventListener("input", (e) => { setN((e.target as HTMLInputElement).value); });
""",
    ),
    Case(
        "B02", "broken_event_binding", True, "Button on_click passed unbound 1-arg action (missing arg)",
        b_src="""
state { count: Int = 0 }
action add(delta: Int) { count = count + delta }
view app() = page(title: "B", [button("Add", on_click: add)])
""",
        html_src="""<!doctype html><html><body><button id="add">Add</button></body></html>""",
        css_src="",
        ts_src="""let count = 0;
function add(delta: number): void { count += delta; }
document.getElementById("add")!.addEventListener("click", add as unknown as EventListener);
""",
    ),
    Case(
        "B03", "broken_event_binding", True, "Number input bound to a Text-expecting action",
        b_src="""
state { qty: Int = 1, label: Text = "" }
action set_label(s: Text) { label = s }
view app() = page(title: "B", [number_input(label: "Quantity", value: qty, on_input: set_label)])
""",
        html_src="""<!doctype html><html><body><input id="qty" type="number" aria-label="Quantity" /></body></html>""",
        css_src="",
        ts_src="""let label = "";
function setLabel(s: string): void { label = s; }
const inp = document.getElementById("qty") as HTMLInputElement;
inp.addEventListener("input", () => { setLabel(inp.value); });
""",
    ),
    Case(
        "B04", "broken_event_binding", True, "Wrong argument type passed to bound action in on_click",
        b_src="""
enum Tab { Home, Reports }
state { tab: Tab = Tab.Home }
action set_tab(t: Tab) { tab = t }
view app() = page(title: "B", [button("Reports", on_click: set_tab(42))])
""",
        html_src="""<!doctype html><html><body><button id="rep" data-tab="42">Reports</button></body></html>""",
        css_src="",
        ts_src="""type Tab = "Home" | "Reports";
let tab: Tab = "Home";
function setTab(t: Tab): void { tab = t; }
document.getElementById("rep")!.addEventListener("click", () => { setTab(42); });
""",
    ),
    Case(
        "B05", "broken_event_binding", True, "Action mutating an undeclared state key (typo)",
        b_src="""
state { counter: Int = 0 }
action inc() { countr = counter + 1 }
view app() = page(title: "B", [button("Inc", on_click: inc)])
""",
        html_src="""<!doctype html><html><body><button id="inc">Inc</button></body></html>""",
        css_src="",
        ts_src="""const state: Record<string, number> = { counter: 0 };
document.getElementById("inc")!.addEventListener("click", () => { state["countr"] = state["counter"] + 1; });
""",
    ),
    Case(
        "B_CTRL", "broken_event_binding", False, "Clean control: properly typed state, actions, and event handlers",
        b_src="""
state { q: Text = "", count: Int = 0 }
action set_q(v: Text) { q = v }
action add(delta: Int) { count = count + delta }
view app() = page(title: "OK", [
    input(label: "Search", value: q, on_input: set_q),
    button("Add 5", on_click: add(5))
])
""",
        html_src="""<!doctype html><html><body><input id="q" aria-label="Search" /><button id="add">Add 5</button></body></html>""",
        css_src="",
        ts_src="""const state = { q: "", count: 0 };
(document.getElementById("q") as HTMLInputElement).addEventListener("input", (e) => {
  state.q = (e.target as HTMLInputElement).value;
});
document.getElementById("add")!.addEventListener("click", () => { state.count += 5; });
""",
    ),

    # -----------------------------------------------------------------------
    # 6. accessibility_fault (5 faults + 1 control)
    # -----------------------------------------------------------------------
    Case(
        "A01", "accessibility_fault", True, "Empty button accessible name",
        b_src="""
state { n: Int = 0 }
action inc() { n = n + 1 }
view app() = page(title: "A", [button("", on_click: inc)])
""",
        html_src="""<!doctype html><html><body><button id="b"></button></body></html>""",
        css_src="",
        ts_src="""let n = 0; document.getElementById("b")!.addEventListener("click", () => { n += 1; });\n""",
    ),
    Case(
        "A02", "accessibility_fault", True, "Empty accessible label on text input",
        b_src="""
state { q: Text = "" }
action set_q(v: Text) { q = v }
view app() = page(title: "A", [input(label: "", value: q, on_input: set_q)])
""",
        html_src="""<!doctype html><html><body><input id="q" type="text" /></body></html>""",
        css_src="",
        ts_src="""let q = "";
(document.getElementById("q") as HTMLInputElement).addEventListener("input", (e) => { q = (e.target as HTMLInputElement).value; });
""",
    ),
    Case(
        "A03", "accessibility_fault", True, "Invalid heading level (heading 7 outside h1..h6)",
        b_src="""
view app() = page(title: "A", [heading(7, "Invalid Heading")])
""",
        html_src="""<!doctype html><html><body><h7>Invalid Heading</h7></body></html>""",
        css_src="",
        ts_src="""document.getElementById("app")!.innerHTML = "<h7>Invalid Heading</h7>";\n""",
    ),
    Case(
        "A04", "accessibility_fault", True, "Clickable container div without accessible label",
        b_src="""
state { n: Int = 0 }
action inc() { n = n + 1 }
view app() = page(title: "A", [box(on_click: inc, [text("Open")])])
""",
        html_src="""<!doctype html><html><body><div id="clickbox">Open</div></body></html>""",
        css_src="",
        ts_src="""let n = 0; document.getElementById("clickbox")!.addEventListener("click", () => { n += 1; });\n""",
    ),
    Case(
        "A05", "accessibility_fault", True, "SVG graphic with empty accessible label",
        b_src="""
view app() = page(title: "A", [
    svg(label: "", width: 120 as px, height: 60 as px, [
        svg_rect(x: 10, y: 10, width: 80, height: 30, fill: hex("#2563eb"))
    ])
])
""",
        html_src="""<!doctype html><html><body><svg width="120" height="60"><rect x="10" y="10" width="80" height="30" fill="#2563eb"/></svg></body></html>""",
        css_src="",
        ts_src=BASE_TS,
    ),
    Case(
        "A_CTRL", "accessibility_fault", False, "Clean control: accessible page, headings, button, input, and SVG",
        b_src="""
state { q: Text = "", n: Int = 0 }
action set_q(v: Text) { q = v }
action inc() { n = n + 1 }
view app() = page(title: "Accessible App", [
    heading(1, "Dashboard"),
    input(label: "Search", value: q, on_input: set_q),
    button("Refresh", on_click: inc),
    svg(label: "Status bar", width: 120 as px, height: 40 as px, [
        svg_rect(x: 4, y: 8, width: 100, height: 24, fill: hex("#2563eb"))
    ])
])
""",
        html_src="""<!doctype html><html><body><h1>Dashboard</h1><input id="q" aria-label="Search" /><button id="r">Refresh</button></body></html>""",
        css_src="",
        ts_src="""let q = ""; let n = 0;
(document.getElementById("q") as HTMLInputElement).addEventListener("input", (e) => { q = (e.target as HTMLInputElement).value; });
document.getElementById("r")!.addEventListener("click", () => { n += 1; });
""",
    ),
]


def check_b(case: Case, workdir: Path) -> tuple[bool, str]:
    f = workdir / f"{case.cid}.bee"
    f.write_text(case.b_src.strip() + "\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "check", str(f), "--strict"],
        cwd=str(ROOT), capture_output=True, text=True, check=False,
    )
    msg = (proc.stderr or proc.stdout).strip().splitlines()[0] if (proc.stderr or proc.stdout).strip() else ""
    return proc.returncode != 0, msg


def check_ts(case: Case, workdir: Path) -> tuple[bool, str]:
    cdir = workdir / f"ts_{case.cid}"
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "index.html").write_text(case.html_src, encoding="utf-8")
    (cdir / "styles.css").write_text(case.css_src, encoding="utf-8")
    ts_file = cdir / "app.ts"
    ts_file.write_text(case.ts_src, encoding="utf-8")
    proc = subprocess.run(
        [
            str(TSC_BIN), "--strict", "--noEmit",
            "--noImplicitReturns", "--noFallthroughCasesInSwitch",
            "--target", "ES2022", "--lib", "ES2022,DOM",
            str(ts_file),
        ],
        cwd=str(cdir), capture_output=True, text=True, check=False,
    )
    out = (proc.stdout + "\n" + proc.stderr).strip()
    msg = out.splitlines()[0] if out else ""
    return proc.returncode != 0, msg


def main() -> int:
    if not TSC_BIN.exists():
        print(f"ERROR: tsc not found at {TSC_BIN}", file=sys.stderr)
        return 1

    records = []
    with tempfile.TemporaryDirectory(prefix="study_c_") as tmp:
        tmp_path = Path(tmp)
        for case in CASES:
            b_stopped, b_msg = check_b(case, tmp_path)
            ts_stopped, ts_msg = check_ts(case, tmp_path)
            records.append({
                "id": case.cid,
                "category": case.category,
                "is_fault": case.is_fault,
                "title": case.title,
                "b": {"stopped": b_stopped, "diagnostic": b_msg},
                "ts_html_css": {"stopped": ts_stopped, "diagnostic": ts_msg},
            })

    faults = [r for r in records if r["is_fault"]]
    controls = [r for r in records if not r["is_fault"]]
    b_caught = sum(1 for r in faults if r["b"]["stopped"])
    ts_caught = sum(1 for r in faults if r["ts_html_css"]["stopped"])
    b_fp = sum(1 for r in controls if r["b"]["stopped"])
    ts_fp = sum(1 for r in controls if r["ts_html_css"]["stopped"])

    categories = sorted({r["category"] for r in faults})
    by_cat = {}
    for cat in categories:
        cf = [r for r in faults if r["category"] == cat]
        cc = [r for r in controls if r["category"] == cat]
        by_cat[cat] = {
            "faults": len(cf),
            "b_caught": sum(1 for r in cf if r["b"]["stopped"]),
            "ts_caught": sum(1 for r in cf if r["ts_html_css"]["stopped"]),
            "b_fp": sum(1 for r in cc if r["b"]["stopped"]),
            "ts_fp": sum(1 for r in cc if r["ts_html_css"]["stopped"]),
        }

    summary = {
        "study": "Study C — Visual & Interactive False Friends",
        "total_faults": len(faults),
        "total_controls": len(controls),
        "b": {
            "stopped": b_caught,
            "rate": round(b_caught / len(faults), 4),
            "false_positives": b_fp,
            "fp_rate": round(b_fp / len(controls), 4),
        },
        "ts_html_css": {
            "stopped": ts_caught,
            "rate": round(ts_caught / len(faults), 4),
            "false_positives": ts_fp,
            "fp_rate": round(ts_fp / len(controls), 4),
        },
        "by_category": by_cat,
        "cases": records,
    }

    (STUDY_DIR / "results.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md_lines = [
        "# Study C Results: Visual & Interactive False Friends (B 0.21 vs TypeScript + HTML + CSS)",
        "",
        "Measured purely via real static checkers before execution (`b check --strict` vs `tsc --strict --noEmit --noImplicitReturns --noFallthroughCasesInSwitch`).",
        "",
        "## Headline Summary",
        "",
        "| Stack | Planted Faults Stopped | Recall | Clean Controls Rejected (FP) |",
        "|---|---:|---:|---:|",
        f"| **B 0.21 (`b check --strict`)** | **{b_caught} / {len(faults)}** | **{b_caught / len(faults) * 100:.1f}%** | **{b_fp} / {len(controls)} (0.0%)** |" if b_fp == 0 else f"| **B 0.21** | {b_caught} / {len(faults)} | {b_caught / len(faults) * 100:.1f}% | {b_fp} / {len(controls)} |",
        f"| **TypeScript (`tsc --strict`) + HTML + CSS** | {ts_caught} / {len(faults)} | {ts_caught / len(faults) * 100:.1f}% | {ts_fp} / {len(controls)} ({ts_fp / len(controls) * 100:.1f}%) |",
        "",
        "## Breakdown by Category",
        "",
        "| Category | B 0.21 Stopped | TypeScript + HTML + CSS Stopped | B FP | TS FP |",
        "|---|---:|---:|---:|---:|",
    ]
    for cat in categories:
        c = by_cat[cat]
        md_lines.append(f"| `{cat}` | **{c['b_caught']} / {c['faults']}** | {c['ts_caught']} / {c['faults']} | {c['b_fp']} | {c['ts_fp']} |")

    md_lines.extend([
        "",
        "## Reproduce",
        "",
        "```bash",
        "python3 experiments/web-false-friends/run_study.py",
        "```",
        "",
        "Full per-case diagnostics are saved in [`results.json`](results.json).",
    ])
    (STUDY_DIR / "README.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"B 0.21:                 {b_caught}/{len(faults)} ({b_caught/len(faults)*100:.1f}%), FP={b_fp}/{len(controls)}")
    print(f"TypeScript+HTML+CSS:    {ts_caught}/{len(faults)} ({ts_caught/len(faults)*100:.1f}%), FP={ts_fp}/{len(controls)}")
    for cat in categories:
        c = by_cat[cat]
        print(f"  {cat:24s} B={c['b_caught']}/{c['faults']}  TS={c['ts_caught']}/{c['faults']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
