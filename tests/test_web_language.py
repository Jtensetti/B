"""Comprehensive tests for B 0.21: enums, exhaustive match, modules, styles, WCAG contrast, layout units, reactive UI, and Web lowering."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from b_lang.cli import main as cli_main
from b_lang.compiler import compile_b
from b_lang.lowering_js import JavaScriptLowerer
from b_lang.lowering_web import WebLowerer
from b_lang.types import BError


@pytest.fixture(scope="module")
def chrome():
    for name in ("google-chrome", "chromium", "chromium-browser"):
        binary = shutil.which(name)
        if binary:
            return binary
    pytest.skip("Install Chrome or Chromium to run browser tests")


def _run_py(source: str, base_dir: Path | None = None) -> list[str]:
    compiled = compile_b(source, base_dir=base_dir)
    out: list[str] = []
    ns = {"__name__": "__b_test__"}
    orig_print = print
    # Capture stdout via exec override on b_lang.runtime or redirect
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(compiled.code, ns, ns)
    return buf.getvalue().splitlines()


def _run_js(source: str, base_dir: Path | None = None) -> list[str]:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not available")
    compiled = compile_b(source, base_dir=base_dir)
    js = JavaScriptLowerer().lower(compiled.optimized_ir)
    proc = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True)
    return proc.stdout.splitlines()


# ---------------------------------------------------------------------------
# 1. Enums & Exhaustive Match
# ---------------------------------------------------------------------------

def test_enum_and_exhaustive_match_parity():
    src = """
enum Status {
    Open,
    Blocked(reason: Text),
    Done(hours: Int)
}

fn describe(s: Status) -> Text = match s {
    Status.Open => "open",
    Status.Blocked(r) => "blocked: " + r,
    Status.Done(h) => "done in " + to_text(h) + "h"
}

fn is_done(s: Status) -> Bool = match s {
    Status.Done(_) => true,
    _ => false
}

let a = Status.Open
let b = Status.Blocked("waiting on QA")
let c = Status.Done(4)
print(describe(a))
print(describe(b))
print(describe(c))
print(to_text(is_done(a)))
print(to_text(is_done(c)))
print(to_text(a == Status.Open))
print(to_text(a == c))
"""
    py_out = _run_py(src)
    js_out = _run_js(src)
    assert py_out == ["open", "blocked: waiting on QA", "done in 4h", "false", "true", "true", "false"]
    assert js_out == py_out


def test_enum_non_exhaustive_match_rejected():
    src = """
enum Filter { All, Active, Completed }

fn label(f: Filter) -> Text = match f {
    Filter.All => "All",
    Filter.Active => "Active"
}
"""
    with pytest.raises(BError) as exc:
        compile_b(src)
    assert exc.value.code == "E_EXHAUSTIVE"
    assert "Completed" in exc.value.message


def test_enum_duplicate_arm_and_wrong_arity_rejected():
    dup = """
enum Mode { Light, Dark }
fn label(m: Mode) -> Text = match m {
    Mode.Light => "L",
    Mode.Light => "L2",
    Mode.Dark => "D"
}
"""
    with pytest.raises(BError) as exc:
        compile_b(dup)
    assert exc.value.code == "E_MATCH"

    bad_arity = """
enum Res { Ok(v: Int), Err(msg: Text) }
let x = Res.Ok(1, 2)
"""
    with pytest.raises(BError) as exc2:
        compile_b(bad_arity)
    assert exc2.value.code == "E_ARITY"


def test_enum_arm_type_mismatch_rejected():
    src = """
enum Mode { Light, Dark }
fn val(m: Mode) -> Int = match m {
    Mode.Light => 1,
    Mode.Dark => "dark"
}
"""
    with pytest.raises(BError) as exc:
        compile_b(src)
    assert exc.value.code == "E_TYPE"


# ---------------------------------------------------------------------------
# 2. Multi-Module .bee Imports
# ---------------------------------------------------------------------------

def test_multimodule_import_logic_and_styles(tmp_path: Path):
    (tmp_path / "pricing.bee").write_text("""
currency USD
enum Tier { Standard, Pro }
record Item { name: Text, price: USD, tier: Tier }

fn discount_factor(t: Tier) -> Float = match t {
    Tier.Standard => 1.0,
    Tier.Pro => 0.85
}

fn final_price(item: Item) -> USD = item.price * discount_factor(item.tier)
""", encoding="utf-8")

    (tmp_path / "theme.bee").write_text("""
style PageTheme {
    bg: hex("#0f172a"),
    color: hex("#f8fafc"),
    padding: 24 as px
}

style CardTheme {
    bg: hex("#1e293b"),
    color: hex("#f8fafc"),
    padding: 16 as px,
    radius: 12 as px
}
""", encoding="utf-8")

    main_src = """
import "./pricing" as p
import "./theme" as t

let item = p.Item(name: "Cloud", price: 100.0 as p.USD, tier: p.Tier.Pro)
print(to_fixed(p.final_price(item), 2))
"""
    py_out = _run_py(main_src, base_dir=tmp_path)
    js_out = _run_js(main_src, base_dir=tmp_path)
    assert py_out == ["85.00"]
    assert js_out == ["85.00"]


def test_multimodule_cycle_rejected(tmp_path: Path):
    (tmp_path / "a.bee").write_text('import "./b" as b\nlet x = 1\n', encoding="utf-8")
    (tmp_path / "b.bee").write_text('import "./a" as a\nlet y = 2\n', encoding="utf-8")
    with pytest.raises(BError) as exc:
        compile_b((tmp_path / "a.bee").read_text(encoding="utf-8"), base_dir=tmp_path)
    assert exc.value.code == "E_IMPORT_CYCLE"


# ---------------------------------------------------------------------------
# 3. Colors, Styles, WCAG Contrast, Layout Units & Bounds
# ---------------------------------------------------------------------------

def test_color_and_wcag_contrast_checks():
    ok = """
let fg = hex("#0f172a")
let bg = rgb(255, 255, 255)
print(to_text(contrast_ratio(fg, bg) > 15.0))
style GoodCard {
    bg: bg,
    color: fg,
    padding: 16 as px,
    gap: 1.0 as rem,
    width: 100 as pct,
    transition: 150 as ms
}
"""
    assert _run_py(ok) == ["true"]

    bad_contrast = """
style LowContrast {
    bg: hex("#ffffff"),
    color: hex("#94a3b8")
}
"""
    with pytest.raises(BError) as exc:
        compile_b(bad_contrast)
    assert exc.value.code == "E_CONTRAST"

    # Large text (24px bold) passes at 3.1:1 whereas normal text fails
    large_ok = """
style LargeAccent {
    bg: hex("#ffffff"),
    color: hex("#0284c7"),
    size: 24 as px,
    weight: "bold"
}
"""
    compile_b(large_ok)

    # Inherited container contrast clash caught by audit_view_contrast!
    inherited_clash = """
style DarkPage {
    bg: hex("#0f172a"),
    color: hex("#f8fafc")
}
style DarkTextOnly {
    color: hex("#1e293b")
}
view app() = page(title: "Test", style: DarkPage, [
    text("Unreadable dark on dark", style: DarkTextOnly)
])
"""
    with pytest.raises(BError) as exc2:
        compile_b(inherited_clash)
    assert exc2.value.code == "E_CONTRAST"


def test_layout_units_and_bounds_false_friends():
    # Mixing px and rem
    mixed_units = """
let w = (16 as px) + (2 as rem)
"""
    with pytest.raises(BError) as exc:
        compile_b(mixed_units)
    assert exc.value.code == "E_UNIT"

    # Bare integer for padding
    bare_padding = """
style Bad { padding: 16 }
"""
    with pytest.raises(BError) as exc2:
        compile_b(bare_padding)
    assert exc2.value.code == "E_UNIT"

    # Negative width
    neg_width = """
style Neg { width: -20 as px }
"""
    with pytest.raises(BError) as exc3:
        compile_b(neg_width)
    assert exc3.value.code == "E_LAYOUT"

    # Non-positive grid columns
    zero_cols = """
style BadGrid { columns: 0 }
"""
    with pytest.raises(BError) as exc4:
        compile_b(zero_cols)
    assert exc4.value.code == "E_LAYOUT"

    # Unknown style property
    bad_prop = """
style BadProp { colour: hex("#000000") }
"""
    with pytest.raises(BError) as exc5:
        compile_b(bad_prop)
    assert exc5.value.code == "E_STYLE_PROP"


# ---------------------------------------------------------------------------
# 4. State, Actions, Events, and A11y Checks
# ---------------------------------------------------------------------------

def test_a11y_and_event_type_checks():
    # Empty button text -> E_A11Y
    with pytest.raises(BError) as exc:
        compile_b("""
state { n: Int = 0 }
action inc() { n = n + 1 }
view app() = page(title: "A", [button("", on_click: inc)])
""")
    assert exc.value.code == "E_A11Y"

    # Input handler with wrong parameter type (expects Text, got Int) -> E_EVENT
    with pytest.raises(BError) as exc2:
        compile_b("""
state { q: Text = "", n: Int = 0 }
action set_n(v: Int) { n = v }
view app() = page(title: "A", [input(label: "Search", value: q, on_input: set_n)])
""")
    assert exc2.value.code == "E_EVENT"

    # Non-existent state variable mutation -> E_STATE
    with pytest.raises(BError) as exc3:
        compile_b("""
state { n: Int = 0 }
action bad() { missing = 1 }
""")
    assert exc3.value.code == "E_STATE"

    # Heading level out of 1..6 -> E_A11Y
    with pytest.raises(BError) as exc4:
        compile_b("""
view app() = page(title: "A", [heading(7, "Too deep")])
""")
    assert exc4.value.code == "E_A11Y"

    # Clickable box without accessible label -> E_A11Y
    with pytest.raises(BError) as exc5:
        compile_b("""
state { n: Int = 0 }
action inc() { n = n + 1 }
view app() = page(title: "A", [box(on_click: inc, [text("Click")])])
""")
    assert exc5.value.code == "E_A11Y"


# ---------------------------------------------------------------------------
# 5. Real Headless Chromium E2E Test (b build --target web)
# ---------------------------------------------------------------------------

def test_end_to_end_web_app_in_chromium(tmp_path: Path, chrome):
    from playwright.sync_api import sync_playwright

    (tmp_path / "model.bee").write_text("""
currency USD
enum Category { All, Compute, Storage }
record Service { id: Int, name: Text, cat: Category, monthly: USD, active: Bool }

fn cat_name(c: Category) -> Text = match c {
    Category.All => "All",
    Category.Compute => "Compute",
    Category.Storage => "Storage"
}

fn matches_cat(s: Service, f: Category) -> Bool = match f {
    Category.All => true,
    Category.Compute => s.cat == Category.Compute,
    Category.Storage => s.cat == Category.Storage
}
""", encoding="utf-8")

    (tmp_path / "theme.bee").write_text("""
style PageBg {
    bg: hex("#f8fafc"),
    color: hex("#0f172a"),
    padding: 24 as px,
    max_width: 960 as px
}

style CardBox {
    bg: hex("#ffffff"),
    color: hex("#0f172a"),
    padding: 16 as px,
    radius: 12 as px,
    border_color: hex("#cbd5e1"),
    shadow: "sm"
}

style ActiveBtn {
    bg: hex("#1d4ed8"),
    color: hex("#ffffff"),
    radius: 8 as px,
    padding_x: 14 as px,
    padding_y: 8 as px
}

style IdleBtn {
    bg: hex("#e2e8f0"),
    color: hex("#0f172a"),
    radius: 8 as px,
    padding_x: 14 as px,
    padding_y: 8 as px
}
""", encoding="utf-8")

    app_file = tmp_path / "app.bee"
    app_file.write_text("""
import "./model" as m
import "./theme" as t

let initial_services: List[m.Service] = [
    m.Service(id: 1, name: "API Cluster", cat: m.Category.Compute, monthly: 400.0 as m.USD, active: true),
    m.Service(id: 2, name: "Worker Pool", cat: m.Category.Compute, monthly: 250.0 as m.USD, active: true),
    m.Service(id: 3, name: "Archive Vault", cat: m.Category.Storage, monthly: 150.0 as m.USD, active: false)
]

state {
    services: List[m.Service] = initial_services,
    filter: m.Category = m.Category.All,
    query: Text = "",
    active_only: Bool = false,
    budget: Float = 1000.0
}

action set_filter(f: m.Category) {
    filter = f
}

action set_query(q: Text) {
    query = q
}

action set_active_only(flag: Bool) {
    active_only = flag
}

action set_budget(v: Float) {
    budget = v
}

action bump_service(target_id: Int) {
    services = [
        if s.id == target_id then s with { monthly: s.monthly + (50.0 as m.USD) } else s
        for s in services
    ]
}

let visible = [
    s for s in services
    where m.matches_cat(s, filter)
       and (not active_only or s.active)
       and str_contains(str_lower(s.name), str_lower(query))
]

let stats = summarize s in visible {
    total: sum s.monthly
    count: count
}

let chart_bars = [
    record { label: s.name, value: scalar(s.monthly), color: hex("#2563eb") }
    for s in visible
]

view filter_btn(label: Text, target: m.Category) = button(
    label,
    on_click: set_filter(target),
    style: if filter == target then t.ActiveBtn else t.IdleBtn
)

view service_card(s: m.Service) = card(style: t.CardBox, [
    row([
        heading(3, s.name),
        badge(m.cat_name(s.cat), style: t.IdleBtn)
    ]),
    text("Monthly: $" + to_fixed(s.monthly, 2)),
    button("Add $50 to " + s.name, on_click: bump_service(s.id), style: t.ActiveBtn)
])

view app() = page(title: "Cloud Spend Studio", style: t.PageBg, [
    heading(1, "Cloud Spend Studio"),
    row([
        filter_btn("All", m.Category.All),
        filter_btn("Compute", m.Category.Compute),
        filter_btn("Storage", m.Category.Storage)
    ]),
    row([
        input(label: "Search services", value: query, on_input: set_query),
        number_input(label: "Budget USD", value: budget, on_input: set_budget),
        toggle(label: "Active only", checked: active_only, on_toggle: set_active_only)
    ]),
    grid([
        metric("Visible Services", to_text(stats.count), style: t.CardBox),
        metric("Monthly Total", "$" + to_fixed(stats.total, 2), style: t.CardBox)
    ]),
    progress_bar(label: "Budget Usage", value: scalar(stats.total), max: budget, color: hex("#1d4ed8")),
    bar_chart(label: "Service Spend Breakdown", items: chart_bars, width: 520 as px, height: 140 as px),
    grid([service_card(s) for s in visible])
])
""", encoding="utf-8")

    out_html = tmp_path / "dist" / "index.html"
    rc = cli_main(["build", str(app_file), "--strict", "--target", "web", "-o", str(out_html)])
    assert rc == 0
    assert out_html.exists()

    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(chrome), headless=True, args=["--no-sandbox"])
        page = browser.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.goto(out_html.as_uri())

        assert page.title() == "Cloud Spend Studio"
        assert page.locator('[data-metric-label="Visible Services"] .b-metric-value').inner_text() == "3"
        assert page.locator('[data-metric-label="Monthly Total"] .b-metric-value').inner_text() == "$800.00"
        assert page.locator('svg[aria-label="Service Spend Breakdown"] rect').count() == 3
        assert page.locator('[role="progressbar"]').get_attribute("aria-valuenow") == "800"

        # Filter to Compute
        page.get_by_role("button", name="Compute").click()
        assert page.locator('[data-metric-label="Visible Services"] .b-metric-value').inner_text() == "2"
        assert page.locator('[data-metric-label="Monthly Total"] .b-metric-value').inner_text() == "$650.00"
        assert page.locator('svg[aria-label="Service Spend Breakdown"] rect').count() == 2

        # Parameterized bound action: bump API Cluster by $50
        page.get_by_role("button", name="Add $50 to API Cluster").click()
        assert page.locator('[data-metric-label="Monthly Total"] .b-metric-value').inner_text() == "$700.00"

        # Search input typing
        page.get_by_label("Search services").fill("worker")
        assert page.locator('[data-metric-label="Visible Services"] .b-metric-value').inner_text() == "1"
        assert page.locator('[data-metric-label="Monthly Total"] .b-metric-value').inner_text() == "$250.00"

        # Clear search & filter All, toggle Active only
        page.get_by_label("Search services").fill("")
        page.get_by_role("button", name="All").click()
        assert page.locator('[data-metric-label="Visible Services"] .b-metric-value').inner_text() == "3"
        page.get_by_label("Active only").check()
        assert page.locator('[data-metric-label="Visible Services"] .b-metric-value').inner_text() == "2"

        # Verify computed CSS came from B styles
        bg = page.locator(".b-page").evaluate("el => getComputedStyle(el).backgroundColor")
        assert bg == "rgb(248, 250, 252)"

        browser.close()

    assert errors == []


def test_style_extends_and_conditional_contrast():
    # Child overrides color to clash with parent bg
    with pytest.raises(BError) as exc:
        compile_b("""
style DarkBase { bg: hex("#0f172a"), color: hex("#f8fafc"), padding: 12 as px }
style BadChild extends DarkBase { color: hex("#334155") }
""")
    assert exc.value.code == "E_CONTRAST"

    # Conditional style branch clashing with container bg
    with pytest.raises(BError) as exc2:
        compile_b("""
style DarkPage { bg: hex("#0f172a"), color: hex("#f8fafc") }
style GoodText { color: hex("#e2e8f0") }
style BadText { color: hex("#1e293b") }
state { flag: Bool = true }
view app() = page(title: "T", style: DarkPage, [
    text("hello", style: if flag then GoodText else BadText)
])
""")
    assert exc2.value.code == "E_CONTRAST"


def test_web_build_requires_app_view(tmp_path: Path):
    f = tmp_path / "no_app.bee"
    f.write_text("let x = 1\n", encoding="utf-8")
    assert cli_main(["build", str(f), "--target", "web"]) == 1


def test_select_and_custom_svg_in_chromium(tmp_path: Path, chrome):
    from playwright.sync_api import sync_playwright

    src = tmp_path / "svg_app.bee"
    src.write_text("""
state {
    mode: Text = "Normal",
    points: List[Int] = [10, 25, 20, 40]
}

action set_mode(m: Text) { mode = m }

let spikes = count adjacent a, b in points where b > a

view app() = page(title: "Telemetry", [
    heading(1, "Telemetry"),
    select(label: "Mode", value: mode, options: ["Normal", "Alert"], on_change: set_mode),
    metric("Spikes", to_text(spikes)),
    metric("Parsed reading", to_text(to_int(" +7 ") + to_float("2.5e0"))),
    metric("Active Mode", mode),
    svg(label: "Sparkline", width: 200 as px, height: 80 as px, [
        svg_line(x1: 10, y1: 60, x2: 190, y2: 20, stroke: hex("#2563eb"), stroke_width: 3),
        svg_circle(cx: 190, cy: 20, r: 5, fill: hex("#dc2626")),
        svg_text(x: 12, y: 18, text: mode, fill: hex("#0f172a"), size: 12 as px)
    ])
])
""", encoding="utf-8")
    out = tmp_path / "index.html"
    assert cli_main(["build", str(src), "--strict", "--target", "web", "-o", str(out)]) == 0
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(chrome), headless=True, args=["--no-sandbox"])
        page = browser.new_page()
        page.goto(out.as_uri())
        assert page.locator('[data-metric-label="Spikes"] .b-metric-value').inner_text() == "2"
        assert page.locator('[data-metric-label="Parsed reading"] .b-metric-value').inner_text() == "9.5"
        assert page.locator('svg[aria-label="Sparkline"] circle').count() == 1
        assert page.locator('svg[aria-label="Sparkline"] text').text_content() == "Normal"
        page.get_by_label("Mode").select_option("Alert")
        assert page.locator('[data-metric-label="Active Mode"] .b-metric-value').inner_text() == "Alert"
        assert page.locator('svg[aria-label="Sparkline"] text').text_content() == "Alert"
        browser.close()


def test_unified_033_examples_knowledge_and_web_in_chromium(tmp_path: Path, chrome):
    """Verify B 0.33 features (know kalender, by examples, core words) compile and run live inside --target web."""
    from playwright.sync_api import sync_playwright

    src = tmp_path / "unified_app.bee"
    src.write_text("""
know kalender

fn biljett(barn: Bool, dag: Text) -> Int pure by examples
example biljett(false, "måndag") == 100
example biljett(true, "måndag") == 100
example biljett(true, "tisdag") == 100
example biljett(false, "lördag") == 100
example biljett(true, "lördag") == 0
example biljett(true, "söndag") == 0

state {
    barn: Bool = false,
    dag: Text = "måndag"
}

action set_barn(flag: Bool) { barn = flag }
action set_dag(d: Text) { dag = d }

let pris = biljett(barn, dag)
let status_txt = if dag in helg then "Helg" else "Vardag"

style Page { bg: hex("#f8fafc"), color: hex("#0f172a"), padding: 24 as px }
style Card { bg: hex("#ffffff"), color: hex("#0f172a"), padding: 16 as px, radius: 10 as px }

view app() = page(title: "Biljettstudio", style: Page, [
    heading(1, "Biljettstudio"),
    row([
        select(label: "Dag", value: dag, options: ["måndag", "lördag", "söndag"], on_change: set_dag),
        toggle(label: "Barn", checked: barn, on_toggle: set_barn)
    ]),
    grid([
        metric("Typ", status_txt, style: Card),
        metric("Pris", text(pris) + " kr", style: Card)
    ])
])
""", encoding="utf-8")
    out = tmp_path / "unified.html"
    assert cli_main(["build", str(src), "--strict", "--target", "web", "-o", str(out)]) == 0
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(chrome), headless=True, args=["--no-sandbox"])
        page = browser.new_page()
        page.goto(out.as_uri())
        assert page.locator('[data-metric-label="Typ"] .b-metric-value').inner_text() == "Vardag"
        assert page.locator('[data-metric-label="Pris"] .b-metric-value').inner_text() == "100 kr"
        page.get_by_label("Dag").select_option("söndag")
        page.get_by_label("Barn").check()
        assert page.locator('[data-metric-label="Typ"] .b-metric-value').inner_text() == "Helg"
        assert page.locator('[data-metric-label="Pris"] .b-metric-value').inner_text() == "0 kr"
        browser.close()
