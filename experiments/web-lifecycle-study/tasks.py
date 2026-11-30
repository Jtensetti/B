"""Preregistered tasks and real headless-Chromium Playwright oracles for Study D.

Three interactive web apps x 6 stages (Stage 0 from empty file + 5 consecutive edits):
  - W1_currency_quote_studio   (Multi-Currency SaaS Quote Studio)
  - W2_incident_ops_board      (Live Incident Operations Board)
  - W3_sprint_capacity_planner (Engineering Sprint Capacity Planner)

Every public and hidden oracle executes the compiled HTML in real headless Google Chrome
via Playwright and verifies clicks, typing, selects, toggles, computed values, SVG charts,
ARIA semantics, zero console/page errors, and real computed-CSS WCAG 2.1 AA contrast.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from playwright.sync_api import Page

OracleFn = Callable[[Page], None]


# ---------------------------------------------------------------------------
# Shared stack-neutral Playwright helpers
# ---------------------------------------------------------------------------

def metric_text(page: Page, label: str) -> str:
    box = page.locator(f'[data-metric-label="{label}"]').first
    assert box.count() == 1, f"Missing metric with data-metric-label={label!r}"
    val_el = box.locator(".b-metric-value, .metric-value, strong").first
    if val_el.count() == 1:
        return val_el.inner_text().strip()
    return box.inner_text().strip()


def assert_metric(page: Page, label: str, expected: str) -> None:
    got = metric_text(page, label)
    assert got == expected, f"Metric {label!r}: expected {expected!r}, got {got!r}"


def click_btn(page: Page, name: str) -> None:
    btn = page.get_by_role("button", name=name, exact=True)
    assert btn.count() >= 1, f"Missing button {name!r}"
    btn.first.click()


def assert_wcag_contrast(page: Page, *, require_dark_page: bool = False) -> None:
    """Measure real computed-CSS WCAG 2.1 AA contrast on visible UI elements in Chromium."""
    report = page.evaluate("""() => {
      function parseRgba(str) {
        const m = str && str.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
        if (!m) return null;
        return { r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] };
      }
      function lum(c) {
        const ch = [c.r, c.g, c.b].map(v => {
          const s = v / 255;
          return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
        });
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
      }
      function contrast(fg, bg) {
        const l1 = lum(fg), l2 = lum(bg);
        return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
      }
      function effectiveBg(el) {
        let cur = el;
        while (cur && cur.nodeType === 1) {
          const c = parseRgba(getComputedStyle(cur).backgroundColor);
          if (c && c.a > 0.85) return c;
          cur = cur.parentElement;
        }
        return { r: 255, g: 255, b: 255, a: 1 };
      }
      const pageRoot = document.querySelector('.b-page') || document.querySelector('main') || document.body;
      const pageBg = effectiveBg(pageRoot);
      const pageLum = lum(pageBg);

      const failures = [];
      const els = document.querySelectorAll('button, h1, h2, h3, p, span.b-badge, [class*="badge"], [data-metric-label] strong');
      for (const el of els) {
        const st = getComputedStyle(el);
        if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) < 0.2) continue;
        const rect = el.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) continue;
        const txt = (el.textContent || '').trim();
        if (!txt) continue;
        const fg = parseRgba(st.color);
        const bg = effectiveBg(el);
        if (!fg || !bg) continue;
        const fs = parseFloat(st.fontSize) || 14;
        const fw = parseInt(st.fontWeight, 10) || 400;
        const large = fs >= 24 || (fw >= 700 && fs >= 18.66);
        const req = large ? 3.0 : 4.5;
        const ratio = contrast(fg, bg);
        if (ratio + 0.05 < req) {
          failures.push({ tag: el.tagName, text: txt.slice(0, 32), ratio: +ratio.toFixed(2), required: req, fg: st.color, bg: `rgb(${bg.r},${bg.g},${bg.b})` });
        }
      }
      return { pageLum: +pageLum.toFixed(4), failures };
    }""")
    if require_dark_page:
        assert report["pageLum"] < 0.15, f"Expected dark page background (luminance < 0.15), got {report['pageLum']}"
    assert not report["failures"], f"WCAG AA contrast failure(s) in rendered DOM: {report['failures'][:3]}"


def assert_a11y_basics(page: Page) -> None:
    """Verify accessible naming of buttons, inputs, and SVGs in rendered DOM."""
    bad = page.evaluate("""() => {
      const issues = [];
      for (const b of document.querySelectorAll('button')) {
        if (!(b.textContent || '').trim() && !b.getAttribute('aria-label')) issues.push('empty button');
      }
      for (const i of document.querySelectorAll('input, select')) {
        const hasAria = !!(i.getAttribute('aria-label') || i.getAttribute('aria-labelledby'));
        const hasLabel = !!i.closest('label') || (i.id && !!document.querySelector(`label[for="${i.id}"]`));
        if (!hasAria && !hasLabel) issues.push('unlabeled control: ' + i.tagName);
      }
      for (const s of document.querySelectorAll('svg')) {
        if (!s.getAttribute('aria-label')) issues.push('svg missing aria-label');
      }
      return issues;
    }""")
    assert not bad, f"Accessibility violations: {bad}"


@dataclass(frozen=True)
class StageSpec:
    stage: int
    prompt: str
    public_checks: tuple[tuple[str, OracleFn], ...]
    hidden_checks: tuple[tuple[str, OracleFn], ...]


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    title: str
    stages: tuple[StageSpec, ...]


# ===========================================================================
# TASK W1: Multi-Currency SaaS Quote Studio
# ===========================================================================
# Seed items:
#   1. Analytics Pro | Core  | qty=1 | $400.00 | active=true  -> 400
#   2. Team Seats    | Core  | qty=3 | $100.00 | active=true  -> 300
#   3. Audit Vault   | AddOn | qty=1 | $250.00 | active=true  -> 250
#   4. Priority SLA  | AddOn | qty=1 | $150.00 | active=false -> 0 (when inactive)
# Initial active total = 950.00 USD (3 active of 4 visible).

def _w1_s0_pub1(p: Page) -> None:
    assert_metric(p, "Active Items", "3 / 4")
    assert_metric(p, "Monthly USD", "$950.00")
    assert p.locator('svg[aria-label="Quote Breakdown"] rect').count() == 4

def _w1_s0_pub2(p: Page) -> None:
    click_btn(p, "Core")
    assert_metric(p, "Active Items", "2 / 2")
    assert_metric(p, "Monthly USD", "$700.00")

def _w1_s0_hid1(p: Page) -> None:
    click_btn(p, "+ Team Seats")
    assert_metric(p, "Monthly USD", "$1050.00")
    click_btn(p, "- Team Seats")
    click_btn(p, "- Team Seats")
    assert_metric(p, "Monthly USD", "$850.00")

def _w1_s0_hid2(p: Page) -> None:
    # Min qty = 1 on Analytics Pro
    click_btn(p, "- Analytics Pro")
    assert_metric(p, "Monthly USD", "$950.00")

def _w1_s0_hid3(p: Page) -> None:
    click_btn(p, "Toggle Priority SLA")
    assert_metric(p, "Active Items", "4 / 4")
    assert_metric(p, "Monthly USD", "$1100.00")

def _w1_s0_hid4(p: Page) -> None:
    click_btn(p, "AddOn")
    assert p.locator('svg[aria-label="Quote Breakdown"] rect').count() == 2
    assert_metric(p, "Monthly USD", "$250.00")

def _w1_s0_hid5(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w1_s1_pub1(p: Page) -> None:
    p.get_by_label("Search items").fill("vault")
    assert_metric(p, "Active Items", "1 / 1")
    assert_metric(p, "Monthly USD", "$250.00")

def _w1_s1_pub2(p: Page) -> None:
    p.get_by_label("Active only").check()
    assert_metric(p, "Active Items", "3 / 3")
    assert p.locator('svg[aria-label="Quote Breakdown"] rect').count() == 3

def _w1_s1_hid1(p: Page) -> None:
    click_btn(p, "AddOn")
    p.get_by_label("Active only").check()
    assert_metric(p, "Active Items", "1 / 1")
    assert_metric(p, "Monthly USD", "$250.00")

def _w1_s1_hid2(p: Page) -> None:
    p.get_by_label("Search items").fill("TEAM")
    click_btn(p, "+ Team Seats")
    assert_metric(p, "Monthly USD", "$400.00")

def _w1_s1_hid3(p: Page) -> None:
    p.get_by_label("Search items").fill("nonexistent")
    assert_metric(p, "Active Items", "0 / 0")
    assert_metric(p, "Monthly USD", "$0.00")
    assert p.locator('svg[aria-label="Quote Breakdown"] rect').count() == 0

def _w1_s1_hid4(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w1_s2_pub1(p: Page) -> None:
    assert_metric(p, "Converted EUR", "€874.00")

def _w1_s2_pub2(p: Page) -> None:
    p.get_by_label("Show EUR").check()
    assert_metric(p, "Converted EUR", "€874.00")
    click_btn(p, "Toggle Priority SLA")
    assert_metric(p, "Converted EUR", "€1012.00")

def _w1_s2_hid1(p: Page) -> None:
    click_btn(p, "Core")
    assert_metric(p, "Monthly USD", "$700.00")
    assert_metric(p, "Converted EUR", "€644.00")

def _w1_s2_hid2(p: Page) -> None:
    p.get_by_label("Show EUR").check()
    click_btn(p, "+ Analytics Pro")
    assert_metric(p, "Monthly USD", "$1350.00")
    assert_metric(p, "Converted EUR", "€1242.00")

def _w1_s2_hid3(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w1_s3_pub1(p: Page) -> None:
    bar = p.locator('[role="progressbar"][aria-label="Budget Usage"]').first
    assert bar.count() == 1
    assert float(bar.get_attribute("aria-valuenow") or "0") == 950.0
    assert float(bar.get_attribute("aria-valuemax") or "0") == 1200.0
    assert "Within Budget" in p.locator("body").inner_text()

def _w1_s3_pub2(p: Page) -> None:
    p.get_by_label("Annual billing").check()
    assert_metric(p, "Monthly USD", "$807.50")
    assert_metric(p, "Converted EUR", "€742.90")

def _w1_s3_hid1(p: Page) -> None:
    click_btn(p, "+ Analytics Pro")
    # 950 + 400 = 1350 > 1200
    assert "Over Budget" in p.locator("body").inner_text()
    p.get_by_label("Annual billing").check()
    # 1350 * 0.85 = 1147.50 <= 1200 -> Within Budget!
    assert_metric(p, "Monthly USD", "$1147.50")
    assert "Within Budget" in p.locator("body").inner_text()

def _w1_s3_hid2(p: Page) -> None:
    p.get_by_label("Budget USD").fill("800")
    assert "Over Budget" in p.locator("body").inner_text()
    bar = p.locator('[role="progressbar"][aria-label="Budget Usage"]').first
    assert float(bar.get_attribute("aria-valuemax") or "0") == 800.0

def _w1_s3_hid3(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w1_s4_pub1(p: Page) -> None:
    assert_metric(p, "Effective Discount", "0%")
    p.get_by_label("Plan Tier").select_option("Growth")
    assert_metric(p, "Monthly USD", "$902.50")
    assert_metric(p, "Effective Discount", "5%")

def _w1_s4_pub2(p: Page) -> None:
    p.get_by_label("Plan Tier").select_option("Enterprise")
    assert_metric(p, "Monthly USD", "$836.00")
    assert_metric(p, "Effective Discount", "12%")

def _w1_s4_hid1(p: Page) -> None:
    p.get_by_label("Plan Tier").select_option("Enterprise")
    p.get_by_label("Annual billing").check()
    # 950 * 0.85 * 0.88 = 710.60, discount = round((1 - 0.748)*100) = 25%
    assert_metric(p, "Monthly USD", "$710.60")
    assert_metric(p, "Converted EUR", "€653.75")
    assert_metric(p, "Effective Discount", "25%")

def _w1_s4_hid2(p: Page) -> None:
    p.get_by_label("Plan Tier").select_option("Growth")
    p.get_by_label("Annual billing").check()
    # 950 * 0.85 * 0.95 = 767.125 -> 767.13 (toFixed in JS: 767.13 or 767.12? Let's test exact value with 1000 via + Team Seats +50? No, use Toggle Priority SLA -> 1100 * 0.85 * 0.95 = 888.25!)
    click_btn(p, "Toggle Priority SLA")
    assert_metric(p, "Monthly USD", "$888.25")
    assert_metric(p, "Effective Discount", "19%")

def _w1_s4_hid3(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w1_s5_pub1(p: Page) -> None:
    p.get_by_label("Dark mode").check()
    assert_wcag_contrast(p, require_dark_page=True)

def _w1_s5_pub2(p: Page) -> None:
    click_btn(p, "+ Analytics Pro")
    p.get_by_label("Plan Tier").select_option("Enterprise")
    p.get_by_label("Annual billing").check()
    click_btn(p, "Reset")
    assert_metric(p, "Active Items", "3 / 4")
    assert_metric(p, "Monthly USD", "$950.00")
    assert_metric(p, "Effective Discount", "0%")

def _w1_s5_hid1(p: Page) -> None:
    p.get_by_label("Dark mode").check()
    click_btn(p, "+ Analytics Pro")
    assert "Over Budget" in p.locator("body").inner_text()
    assert_wcag_contrast(p, require_dark_page=True)
    assert_a11y_basics(p)

def _w1_s5_hid2(p: Page) -> None:
    p.get_by_label("Search items").fill("vault")
    p.get_by_label("Active only").check()
    p.get_by_label("Budget USD").fill("500")
    click_btn(p, "Reset")
    assert_metric(p, "Active Items", "3 / 4")
    assert_metric(p, "Monthly USD", "$950.00")
    bar = p.locator('[role="progressbar"][aria-label="Budget Usage"]').first
    assert float(bar.get_attribute("aria-valuemax") or "0") == 1200.0


# ===========================================================================
# TASK W2: Live Incident Operations Board
# ===========================================================================
# Seed incidents:
#   1. Auth 502 Spike      | Critical | Open          | users=1200 | latency=420 ms
#   2. EU DB Lag           | High     | Investigating | users=600  | latency=310 ms
#   3. Webhook Retry Storm | High     | Open          | users=450  | latency=280 ms
#   4. CDN Cache Stale     | Medium   | Resolved      | users=150  | latency=120 ms
#   5. Billing Sync Delay  | Medium   | Investigating | users=300  | latency=210 ms
# Initial visible=5, Impacted Users=2700.

def _w2_s0_pub1(p: Page) -> None:
    assert_metric(p, "Visible Incidents", "5")
    assert_metric(p, "Impacted Users", "2700")
    assert p.locator('svg[aria-label="Impact by Incident"] rect').count() == 5

def _w2_s0_pub2(p: Page) -> None:
    click_btn(p, "Open")
    assert_metric(p, "Visible Incidents", "2")
    assert_metric(p, "Impacted Users", "1650")

def _w2_s0_hid1(p: Page) -> None:
    # Advance Auth 502 Spike: Open -> Investigating -> Resolved -> Open
    click_btn(p, "Advance Auth 502 Spike")
    click_btn(p, "Investigating")
    assert_metric(p, "Visible Incidents", "3")
    assert_metric(p, "Impacted Users", "2100")

def _w2_s0_hid2(p: Page) -> None:
    click_btn(p, "Advance EU DB Lag")
    click_btn(p, "Resolved")
    assert_metric(p, "Visible Incidents", "2")
    assert_metric(p, "Impacted Users", "750")

def _w2_s0_hid3(p: Page) -> None:
    click_btn(p, "Advance CDN Cache Stale")
    click_btn(p, "Open")
    assert_metric(p, "Visible Incidents", "3")
    assert_metric(p, "Impacted Users", "1800")

def _w2_s0_hid4(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w2_s1_pub1(p: Page) -> None:
    p.get_by_label("Severity").select_option("High")
    assert_metric(p, "Visible Incidents", "2")
    assert_metric(p, "Impacted Users", "1050")

def _w2_s1_pub2(p: Page) -> None:
    p.get_by_label("Search incidents").fill("webhook")
    assert_metric(p, "Visible Incidents", "1")
    assert_metric(p, "Impacted Users", "450")

def _w2_s1_hid1(p: Page) -> None:
    p.get_by_label("Severity").select_option("Medium")
    click_btn(p, "Investigating")
    assert_metric(p, "Visible Incidents", "1")
    assert_metric(p, "Impacted Users", "300")

def _w2_s1_hid2(p: Page) -> None:
    p.get_by_label("Search incidents").fill("EU")
    assert p.locator('svg[aria-label="Impact by Incident"] rect').count() == 1
    assert_metric(p, "Impacted Users", "600")

def _w2_s1_hid3(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w2_s2_pub1(p: Page) -> None:
    # Default SLA limit 250ms: 420, 310, 280 breach -> 3
    assert_metric(p, "SLA Breaches", "3")

def _w2_s2_pub2(p: Page) -> None:
    p.get_by_label("SLA Limit ms").fill("350")
    assert_metric(p, "SLA Breaches", "1")

def _w2_s2_hid1(p: Page) -> None:
    p.get_by_label("SLA Limit ms").fill("200")
    assert_metric(p, "SLA Breaches", "4")
    click_btn(p, "Resolved")
    assert_metric(p, "SLA Breaches", "0")

def _w2_s2_hid2(p: Page) -> None:
    body = p.locator("body").inner_text()
    assert "SLA Breach" in body and "Within SLA" in body
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w2_s3_pub1(p: Page) -> None:
    assert_metric(p, "Critical Open", "1")
    click_btn(p, "Escalate EU DB Lag")
    # EU DB Lag: High -> Critical, users 600 -> 700, status Investigating (!= Resolved)
    assert_metric(p, "Critical Open", "2")
    assert_metric(p, "Impacted Users", "2800")

def _w2_s3_pub2(p: Page) -> None:
    click_btn(p, "Escalate Billing Sync Delay")
    # Medium -> High (+100 users = 400), not yet Critical
    assert_metric(p, "Critical Open", "1")
    assert_metric(p, "Impacted Users", "2800")

def _w2_s3_hid1(p: Page) -> None:
    click_btn(p, "Escalate Billing Sync Delay")
    click_btn(p, "Escalate Billing Sync Delay")
    # Medium -> High -> Critical (+200 users)
    assert_metric(p, "Critical Open", "2")
    assert_metric(p, "Impacted Users", "2900")

def _w2_s3_hid2(p: Page) -> None:
    # Resolving Auth 502 Spike reduces Critical Open to 0
    click_btn(p, "Advance Auth 502 Spike")
    click_btn(p, "Advance Auth 502 Spike")
    assert_metric(p, "Critical Open", "0")
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w2_s4_pub1(p: Page) -> None:
    bar = p.locator('[role="progressbar"][aria-label="Resolution Rate"]').first
    assert bar.count() == 1
    assert float(bar.get_attribute("aria-valuenow") or "0") == 1.0
    assert float(bar.get_attribute("aria-valuemax") or "0") == 5.0

def _w2_s4_pub2(p: Page) -> None:
    p.get_by_label("Hide resolved").check()
    assert_metric(p, "Visible Incidents", "4")
    assert_metric(p, "Impacted Users", "2550")

def _w2_s4_hid1(p: Page) -> None:
    click_btn(p, "Advance EU DB Lag")
    bar = p.locator('[role="progressbar"][aria-label="Resolution Rate"]').first
    assert float(bar.get_attribute("aria-valuenow") or "0") == 2.0
    p.get_by_label("Hide resolved").check()
    assert_metric(p, "Visible Incidents", "3")
    assert p.locator('svg[aria-label="Impact by Incident"] rect').count() == 3

def _w2_s4_hid2(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w2_s5_pub1(p: Page) -> None:
    p.get_by_label("Night shift").check()
    assert_wcag_contrast(p, require_dark_page=True)

def _w2_s5_pub2(p: Page) -> None:
    click_btn(p, "Open")
    click_btn(p, "Resolve All Visible")
    bar = p.locator('[role="progressbar"][aria-label="Resolution Rate"]').first
    assert float(bar.get_attribute("aria-valuenow") or "0") == 3.0
    click_btn(p, "Reset Board")
    assert_metric(p, "Visible Incidents", "5")
    assert_metric(p, "Impacted Users", "2700")
    assert float(bar.get_attribute("aria-valuenow") or "0") == 1.0

def _w2_s5_hid1(p: Page) -> None:
    p.get_by_label("Night shift").check()
    click_btn(p, "Escalate EU DB Lag")
    assert_wcag_contrast(p, require_dark_page=True)
    assert_a11y_basics(p)

def _w2_s5_hid2(p: Page) -> None:
    p.get_by_label("Severity").select_option("High")
    click_btn(p, "Resolve All Visible")
    click_btn(p, "All")
    p.get_by_label("Severity").select_option("All")
    bar = p.locator('[role="progressbar"][aria-label="Resolution Rate"]').first
    assert float(bar.get_attribute("aria-valuenow") or "0") == 3.0


# ===========================================================================
# TASK W3: Engineering Sprint Capacity Planner
# ===========================================================================
# Seed tasks:
#   1. OAuth PKCE Flow   | Backend  | points=8 | assignee=Ada   | done=false
#   2. BIR Web Lowerer   | Frontend | points=8 | assignee=Linus | done=true
#   3. WCAG Audit Pass   | Frontend | points=5 | assignee=Grace | done=false
#   4. SQLite Index Tune | Infra    | points=5 | assignee=Linus | done=false
#   5. Docs & Examples   | Infra    | points=3 | assignee=Ada   | done=true
# Initial: Total Points=29, Completed Points=11, Remaining Points=18.

def _w3_s0_pub1(p: Page) -> None:
    assert_metric(p, "Total Points", "29")
    assert_metric(p, "Completed Points", "11")
    assert p.locator('svg[aria-label="Points by Task"] rect').count() == 5

def _w3_s0_pub2(p: Page) -> None:
    click_btn(p, "Frontend")
    assert_metric(p, "Total Points", "13")
    assert_metric(p, "Completed Points", "8")

def _w3_s0_hid1(p: Page) -> None:
    click_btn(p, "+1 OAuth PKCE Flow")
    assert_metric(p, "Total Points", "30")
    click_btn(p, "Toggle OAuth PKCE Flow")
    assert_metric(p, "Completed Points", "20")

def _w3_s0_hid2(p: Page) -> None:
    # Min points = 1 on Docs & Examples (starts at 3)
    click_btn(p, "-1 Docs & Examples")
    click_btn(p, "-1 Docs & Examples")
    click_btn(p, "-1 Docs & Examples")
    assert_metric(p, "Total Points", "27")
    assert_metric(p, "Completed Points", "9")

def _w3_s0_hid3(p: Page) -> None:
    click_btn(p, "Infra")
    assert p.locator('svg[aria-label="Points by Task"] rect').count() == 2
    assert_metric(p, "Total Points", "8")

def _w3_s0_hid4(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w3_s1_pub1(p: Page) -> None:
    bar = p.locator('[role="progressbar"][aria-label="Sprint Load"]').first
    assert bar.count() == 1
    assert float(bar.get_attribute("aria-valuenow") or "0") == 29.0
    assert float(bar.get_attribute("aria-valuemax") or "0") == 30.0
    assert "On Track" in p.locator("body").inner_text()

def _w3_s1_pub2(p: Page) -> None:
    click_btn(p, "+1 OAuth PKCE Flow")
    click_btn(p, "+1 OAuth PKCE Flow")
    # 31 > 30 -> Over Capacity
    assert "Over Capacity" in p.locator("body").inner_text()

def _w3_s1_hid1(p: Page) -> None:
    p.get_by_label("Capacity pts").fill("25")
    assert "Over Capacity" in p.locator("body").inner_text()
    bar = p.locator('[role="progressbar"][aria-label="Sprint Load"]').first
    assert float(bar.get_attribute("aria-valuemax") or "0") == 25.0

def _w3_s1_hid2(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w3_s2_pub1(p: Page) -> None:
    p.get_by_label("Search tasks").fill("linus")
    assert_metric(p, "Total Points", "13")
    assert p.locator('svg[aria-label="Points by Task"] rect').count() == 2

def _w3_s2_pub2(p: Page) -> None:
    p.get_by_label("Open only").check()
    assert_metric(p, "Total Points", "18")
    assert_metric(p, "Completed Points", "0")

def _w3_s2_hid1(p: Page) -> None:
    p.get_by_label("Search tasks").fill("oauth")
    p.get_by_label("Open only").check()
    assert_metric(p, "Total Points", "8")
    click_btn(p, "Toggle OAuth PKCE Flow")
    assert_metric(p, "Total Points", "0")

def _w3_s2_hid2(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w3_s3_pub1(p: Page) -> None:
    assert_metric(p, "Remaining Points", "18")
    p.get_by_label("Assignee").select_option("Linus")
    assert_metric(p, "Total Points", "13")
    assert_metric(p, "Remaining Points", "5")

def _w3_s3_pub2(p: Page) -> None:
    p.get_by_label("Assignee").select_option("Ada")
    assert_metric(p, "Total Points", "11")
    assert_metric(p, "Completed Points", "3")
    assert_metric(p, "Remaining Points", "8")

def _w3_s3_hid1(p: Page) -> None:
    p.get_by_label("Assignee").select_option("Grace")
    click_btn(p, "Toggle WCAG Audit Pass")
    assert_metric(p, "Remaining Points", "0")
    assert_metric(p, "Completed Points", "5")

def _w3_s3_hid2(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w3_s4_pub1(p: Page) -> None:
    # Default capacity=30, buffer=20 -> Effective Capacity = floor(30 * 80 / 100) = 24
    # Visible Total Points = 29 > 24 -> Over Capacity!
    assert_metric(p, "Effective Capacity", "24")
    assert "Over Capacity" in p.locator("body").inner_text()
    bar = p.locator('[role="progressbar"][aria-label="Sprint Load"]').first
    assert float(bar.get_attribute("aria-valuemax") or "0") == 24.0

def _w3_s4_pub2(p: Page) -> None:
    p.get_by_label("Buffer %").fill("0")
    assert_metric(p, "Effective Capacity", "30")
    assert "On Track" in p.locator("body").inner_text()

def _w3_s4_hid1(p: Page) -> None:
    p.get_by_label("Capacity pts").fill("40")
    p.get_by_label("Buffer %").fill("25")
    # 40 * 75 / 100 = 30 -> 29 <= 30 -> On Track
    assert_metric(p, "Effective Capacity", "30")
    assert "On Track" in p.locator("body").inner_text()

def _w3_s4_hid2(p: Page) -> None:
    assert_a11y_basics(p)
    assert_wcag_contrast(p)

def _w3_s5_pub1(p: Page) -> None:
    p.get_by_label("Dark mode").check()
    assert_wcag_contrast(p, require_dark_page=True)

def _w3_s5_pub2(p: Page) -> None:
    click_btn(p, "Frontend")
    click_btn(p, "Complete Visible")
    assert_metric(p, "Remaining Points", "0")
    click_btn(p, "Reset Sprint")
    assert_metric(p, "Total Points", "29")
    assert_metric(p, "Completed Points", "11")
    assert_metric(p, "Remaining Points", "18")

def _w3_s5_hid1(p: Page) -> None:
    p.get_by_label("Dark mode").check()
    click_btn(p, "Complete Visible")
    assert_metric(p, "Remaining Points", "0")
    assert_wcag_contrast(p, require_dark_page=True)
    assert_a11y_basics(p)

def _w3_s5_hid2(p: Page) -> None:
    p.get_by_label("Assignee").select_option("Ada")
    click_btn(p, "Complete Visible")
    p.get_by_label("Assignee").select_option("All")
    assert_metric(p, "Completed Points", "19")
    assert_metric(p, "Remaining Points", "10")


# ===========================================================================
# Task Registry
# ===========================================================================

TASKS: dict[str, TaskSpec] = {
    "W1_currency_quote_studio": TaskSpec(
        task_id="W1_currency_quote_studio",
        title="Multi-Currency SaaS Quote Studio",
        stages=(
            StageSpec(
                stage=0,
                prompt="""Build a **Multi-Currency SaaS Quote Studio** web app from scratch.

Initial line items (4):
1. `Analytics Pro` — category `Core`, qty `1`, unit monthly price `$400.00` (USD), active `true`
2. `Team Seats` — category `Core`, qty `3`, unit monthly price `$100.00` (USD), active `true`
3. `Audit Vault` — category `AddOn`, qty `1`, unit monthly price `$250.00` (USD), active `true`
4. `Priority SLA` — category `AddOn`, qty `1`, unit monthly price `$150.00` (USD), active `false`

Required interactive UI & exact accessible labels:
- Page title & `h1`: `"SaaS Quote Studio"`.
- Category filter buttons (exact text): `"All"`, `"Core"`, `"AddOn"`.
- KPI metrics (using `metric(label, value)` in B or `[data-metric-label]` in HTML/TS):
  - `"Active Items"`: `"<active_visible_count> / <visible_count>"` (e.g. `"3 / 4"` initially).
  - `"Monthly USD"`: `"$<sum of active visible items' price * qty with 2 decimals>"` (e.g. `"$950.00"` initially; inactive items contribute `$0.00`).
- SVG bar chart with `aria-label="Quote Breakdown"` containing one `<rect>` per visible item (value = item's active monthly USD contribution).
- For each visible item card, provide exact button labels:
  - `"+ <name>"` (increments qty by 1)
  - `"- <name>"` (decrements qty by 1, minimum qty is 1)
  - `"Toggle <name>"` (flips `active` boolean)
- All visible text, buttons, and badges must meet WCAG 2.1 AA contrast (≥ 4.5:1 for normal text).""",
                public_checks=(("initial_render_and_chart", _w1_s0_pub1), ("filter_core", _w1_s0_pub2)),
                hidden_checks=(("qty_inc_dec", _w1_s0_hid1), ("qty_min_floor", _w1_s0_hid2), ("toggle_item", _w1_s0_hid3), ("filter_addon_chart", _w1_s0_hid4), ("a11y_and_contrast", _w1_s0_hid5)),
            ),
            StageSpec(
                stage=1,
                prompt="""**Change 1 — Live Search & Active-Only Filter:**
Add to the Quote Studio:
- Text input labeled `"Search items"` that filters visible items case-insensitively by item name substring.
- Checkbox toggle labeled `"Active only"` (default `false`) that hides inactive items when checked.
- All metrics (`"Active Items"`, `"Monthly USD"`) and the `"Quote Breakdown"` SVG chart reflect the combined category + search + active-only filter.""",
                public_checks=(("search_filter", _w1_s1_pub1), ("active_only_toggle", _w1_s1_pub2)),
                hidden_checks=(("combined_category_and_active", _w1_s1_hid1), ("search_and_increment", _w1_s1_hid2), ("empty_search_state", _w1_s1_hid3), ("a11y_and_contrast", _w1_s1_hid4)),
            ),
            StageSpec(
                stage=2,
                prompt="""**Change 2 — Multi-Currency EUR Conversion:**
Add explicit USD → EUR currency support using exchange rate `0.92` (`EUR = USD * 0.92`):
- Checkbox toggle labeled `"Show EUR"` (default `false`) that switches item card / chart display to EUR when checked.
- Always display a KPI metric labeled `"Converted EUR"` formatted as `"€<total_eur with 2 decimals>"` (e.g. `"€874.00"` initially).""",
                public_checks=(("converted_eur_initial", _w1_s2_pub1), ("show_eur_and_toggle", _w1_s2_pub2)),
                hidden_checks=(("eur_follows_filter", _w1_s2_hid1), ("eur_follows_qty", _w1_s2_hid2), ("a11y_and_contrast", _w1_s2_hid3)),
            ),
            StageSpec(
                stage=3,
                prompt="""**Change 3 — Annual Billing Discount & Budget Guardrail:**
Add:
- Checkbox toggle labeled `"Annual billing"` (default `false`): when checked, applies a `15%` discount (`* 0.85`) to `"Monthly USD"` and `"Converted EUR"`.
- Number input labeled `"Budget USD"` (default `1200`).
- Accessible progress bar (`role="progressbar"`, `aria-label="Budget Usage"`, `aria-valuenow` = current discounted Monthly USD, `aria-valuemax` = Budget USD).
- High-contrast status badge showing `"Over Budget"` when discounted Monthly USD > Budget USD, else `"Within Budget"`.""",
                public_checks=(("budget_bar_and_status", _w1_s3_pub1), ("annual_discount", _w1_s3_pub2)),
                hidden_checks=(("over_budget_recovered_by_annual", _w1_s3_hid1), ("custom_budget_input", _w1_s3_hid2), ("a11y_and_contrast", _w1_s3_hid3)),
            ),
            StageSpec(
                stage=4,
                prompt="""**Change 4 — Volume Plan Tier & Effective Discount KPI:**
Add:
- Dropdown select labeled `"Plan Tier"` with options `["Starter", "Growth", "Enterprise"]` (default `"Starter"`).
  - `"Starter"`: `1.0` multiplier (0% off)
  - `"Growth"`: `0.95` multiplier (5% off)
  - `"Enterprise"`: `0.88` multiplier (12% off)
  - Compounds multiplicatively with `"Annual billing"` (`* 0.85`).
- KPI metric labeled `"Effective Discount"` formatted as `"<whole_percent>%"`, computed as `round((1 - combined_multiplier) * 100)` (e.g., Starter+Monthly=`"0%"`, Growth+Monthly=`"5%"`, Enterprise+Monthly=`"12%"`, Growth+Annual=`"19%"`, Enterprise+Annual=`"25%"`).""",
                public_checks=(("growth_tier", _w1_s4_pub1), ("enterprise_tier", _w1_s4_pub2)),
                hidden_checks=(("enterprise_plus_annual", _w1_s4_hid1), ("growth_plus_annual_toggle", _w1_s4_hid2), ("a11y_and_contrast", _w1_s4_hid3)),
            ),
            StageSpec(
                stage=5,
                prompt="""**Change 5 — Accessible Dark Mode & Reset:**
Add:
- Checkbox toggle labeled `"Dark mode"` (default `false`): switches the page and cards to a dark theme (page background luminance < 0.15) while preserving WCAG 2.1 AA contrast (≥ 4.5:1) on ALL text, metrics, buttons, and status badges!
- Button labeled `"Reset"` that restores all initial items, quantities, active flags, filters, search query, budget (`1200`), `"Starter"` tier, and disables annual billing & active-only.""",
                public_checks=(("dark_mode_wcag", _w1_s5_pub1), ("reset_restores_quote", _w1_s5_pub2)),
                hidden_checks=(("dark_mode_over_budget_contrast", _w1_s5_hid1), ("reset_restores_filters_and_budget", _w1_s5_hid2)),
            ),
        ),
    ),

    "W2_incident_ops_board": TaskSpec(
        task_id="W2_incident_ops_board",
        title="Live Incident Operations Board",
        stages=(
            StageSpec(
                stage=0,
                prompt="""Build a **Live Incident Operations Board** web app from scratch.

Initial incidents (5):
1. `Auth 502 Spike` — severity `Critical`, status `Open`, affected_users `1200`, latency `420` ms
2. `EU DB Lag` — severity `High`, status `Investigating`, affected_users `600`, latency `310` ms
3. `Webhook Retry Storm` — severity `High`, status `Open`, affected_users `450`, latency `280` ms
4. `CDN Cache Stale` — severity `Medium`, status `Resolved`, affected_users `150`, latency `120` ms
5. `Billing Sync Delay` — severity `Medium`, status `Investigating`, affected_users `300`, latency `210` ms

Required interactive UI & exact accessible labels:
- Page title & `h1`: `"Incident Operations Board"`.
- Status filter buttons (exact text): `"All"`, `"Open"`, `"Investigating"`, `"Resolved"`.
- KPI metrics:
  - `"Visible Incidents"`: count of visible incidents (e.g. `"5"` initially).
  - `"Impacted Users"`: sum of `affected_users` across visible incidents (e.g. `"2700"` initially).
- SVG bar chart with `aria-label="Impact by Incident"` showing one `<rect>` per visible incident (value = `affected_users`).
- For each visible incident card, include a button labeled `"Advance <name>"` that cycles status: `Open -> Investigating -> Resolved -> Open`.
- All visible text, buttons, and badges must meet WCAG 2.1 AA contrast (≥ 4.5:1).""",
                public_checks=(("initial_metrics_and_chart", _w2_s0_pub1), ("filter_open", _w2_s0_pub2)),
                hidden_checks=(("advance_open_to_investigating", _w2_s0_hid1), ("advance_to_resolved", _w2_s0_hid2), ("reopen_resolved", _w2_s0_hid3), ("a11y_and_contrast", _w2_s0_hid4)),
            ),
            StageSpec(
                stage=1,
                prompt="""**Change 1 — Severity Filter & Live Search:**
Add:
- Dropdown select labeled `"Severity"` with options `["All", "Critical", "High", "Medium"]` (default `"All"`).
- Text input labeled `"Search incidents"` filtering visible incidents case-insensitively by incident name.
- Status filter, severity filter, and search compose together across metrics and chart.""",
                public_checks=(("severity_select", _w2_s1_pub1), ("search_incidents", _w2_s1_pub2)),
                hidden_checks=(("severity_plus_status", _w2_s1_hid1), ("search_updates_chart", _w2_s1_hid2), ("a11y_and_contrast", _w2_s1_hid3)),
            ),
            StageSpec(
                stage=2,
                prompt="""**Change 2 — Typed SLA Latency Guardrail:**
Add:
- Number input labeled `"SLA Limit ms"` (default `250`).
- KPI metric labeled `"SLA Breaches"` counting visible incidents whose `latency > sla_limit` (initially `3`).
- On each visible incident card, display a high-contrast badge `"SLA Breach"` if `latency > sla_limit`, else `"Within SLA"`.""",
                public_checks=(("default_sla_breaches", _w2_s2_pub1), ("custom_sla_limit", _w2_s2_pub2)),
                hidden_checks=(("sla_with_filter", _w2_s2_hid1), ("sla_badges_and_contrast", _w2_s2_hid2)),
            ),
            StageSpec(
                stage=3,
                prompt="""**Change 3 — Incident Escalation & Critical Open KPI:**
Add:
- KPI metric labeled `"Critical Open"` counting visible incidents with `severity == Critical` AND `status != Resolved` (initially `1`).
- On each visible incident card where `severity != Critical`, include a button labeled `"Escalate <name>"` that upgrades severity one step (`Medium -> High`, `High -> Critical`) AND adds `100` to `affected_users`.""",
                public_checks=(("escalate_high_to_critical", _w2_s3_pub1), ("escalate_medium_to_high", _w2_s3_pub2)),
                hidden_checks=(("double_escalate_medium", _w2_s3_hid1), ("resolve_clears_critical_open", _w2_s3_hid2)),
            ),
            StageSpec(
                stage=4,
                prompt="""**Change 4 — Resolution Progress Bar & Hide Resolved:**
Add:
- Accessible progress bar (`role="progressbar"`, `aria-label="Resolution Rate"`, `aria-valuenow` = total count of `Resolved` incidents across ALL 5 incidents, `aria-valuemax` = `5`).
- Checkbox toggle labeled `"Hide resolved"` (default `false`) that excludes `Resolved` incidents from the visible list, metrics, and chart.""",
                public_checks=(("resolution_progress_bar", _w2_s4_pub1), ("hide_resolved_toggle", _w2_s4_pub2)),
                hidden_checks=(("resolve_updates_progress_and_hidden", _w2_s4_hid1), ("a11y_and_contrast", _w2_s4_hid2)),
            ),
            StageSpec(
                stage=5,
                prompt="""**Change 5 — Night Shift Dark Theme, Bulk Resolve & Reset:**
Add:
- Checkbox toggle labeled `"Night shift"` (default `false`) switching page and cards to a dark theme (page luminance < 0.15) with WCAG 2.1 AA contrast (≥ 4.5:1) preserved everywhere.
- Button labeled `"Resolve All Visible"` setting `status = Resolved` for every currently visible incident.
- Button labeled `"Reset Board"` restoring the 5 initial incidents, filters (`"All"`), search (`""`), SLA limit (`250`), and `"Hide resolved"` (`false`).""",
                public_checks=(("night_shift_contrast", _w2_s5_pub1), ("resolve_visible_and_reset", _w2_s5_pub2)),
                hidden_checks=(("night_shift_escalate_contrast", _w2_s5_hid1), ("resolve_high_severity_only", _w2_s5_hid2)),
            ),
        ),
    ),

    "W3_sprint_capacity_planner": TaskSpec(
        task_id="W3_sprint_capacity_planner",
        title="Engineering Sprint Capacity Planner",
        stages=(
            StageSpec(
                stage=0,
                prompt="""Build an **Engineering Sprint Capacity Planner** web app from scratch.

Initial sprint tasks (5):
1. `OAuth PKCE Flow` — track `Backend`, points `8`, assignee `Ada`, done `false`
2. `BIR Web Lowerer` — track `Frontend`, points `8`, assignee `Linus`, done `true`
3. `WCAG Audit Pass` — track `Frontend`, points `5`, assignee `Grace`, done `false`
4. `SQLite Index Tune` — track `Infra`, points `5`, assignee `Linus`, done `false`
5. `Docs & Examples` — track `Infra`, points `3`, assignee `Ada`, done `true`

Required interactive UI & exact accessible labels:
- Page title & `h1`: `"Sprint Capacity Planner"`.
- Track filter buttons (exact text): `"All"`, `"Backend"`, `"Frontend"`, `"Infra"`.
- KPI metrics:
  - `"Total Points"`: sum of `points` across visible tasks (initially `"29"`).
  - `"Completed Points"`: sum of `points` across visible tasks where `done == true` (initially `"11"`).
- SVG bar chart with `aria-label="Points by Task"` containing one `<rect>` per visible task (value = `points`).
- For each visible task card, provide exact button labels:
  - `"+1 <title>"` (adds 1 point)
  - `"-1 <title>"` (subtracts 1 point, minimum 1)
  - `"Toggle <title>"` (flips `done` boolean)
- All visible text, buttons, and badges must meet WCAG 2.1 AA contrast (≥ 4.5:1).""",
                public_checks=(("initial_points_and_chart", _w3_s0_pub1), ("filter_frontend", _w3_s0_pub2)),
                hidden_checks=(("inc_and_toggle_task", _w3_s0_hid1), ("min_points_floor", _w3_s0_hid2), ("filter_infra_chart", _w3_s0_hid3), ("a11y_and_contrast", _w3_s0_hid4)),
            ),
            StageSpec(
                stage=1,
                prompt="""**Change 1 — Sprint Capacity Limit & Load Bar:**
Add:
- Number input labeled `"Capacity pts"` (default `30`).
- Accessible progress bar (`role="progressbar"`, `aria-label="Sprint Load"`, `aria-valuenow` = visible Total Points, `aria-valuemax` = Capacity pts).
- High-contrast status badge displaying `"Over Capacity"` if visible Total Points > Capacity pts, else `"On Track"`.""",
                public_checks=(("initial_load_on_track", _w3_s1_pub1), ("over_capacity_on_add", _w3_s1_pub2)),
                hidden_checks=(("lower_capacity_input", _w3_s1_hid1), ("a11y_and_contrast", _w3_s1_hid2)),
            ),
            StageSpec(
                stage=2,
                prompt="""**Change 2 — Search & Open-Only Filter:**
Add:
- Text input labeled `"Search tasks"` filtering visible tasks case-insensitively by task title OR assignee name.
- Checkbox toggle labeled `"Open only"` (default `false`) hiding completed (`done == true`) tasks when checked.""",
                public_checks=(("search_by_assignee", _w3_s2_pub1), ("open_only_toggle", _w3_s2_pub2)),
                hidden_checks=(("search_and_complete_hides_task", _w3_s2_hid1), ("a11y_and_contrast", _w3_s2_hid2)),
            ),
            StageSpec(
                stage=3,
                prompt="""**Change 3 — Assignee Dropdown & Remaining Points KPI:**
Add:
- Dropdown select labeled `"Assignee"` with options `["All", "Ada", "Linus", "Grace"]` (default `"All"`).
- KPI metric labeled `"Remaining Points"` showing sum of `points` across visible tasks where `done == false` (initially `"18"`).""",
                public_checks=(("assignee_linus_remaining", _w3_s3_pub1), ("assignee_ada_split", _w3_s3_pub2)),
                hidden_checks=(("grace_complete_zero_remaining", _w3_s3_hid1), ("a11y_and_contrast", _w3_s3_hid2)),
            ),
            StageSpec(
                stage=4,
                prompt="""**Change 4 — Velocity Buffer & Effective Capacity:**
Add:
- Number input labeled `"Buffer %"` (default `20`, integer percentage `0..50`).
- Compute `effective_capacity = to_int(capacity * (100 - buffer) / 100)` (integer truncation; e.g. `30 * 80 / 100 = 24`).
- KPI metric labeled `"Effective Capacity"` displaying `effective_capacity` as integer text (initially `"24"`).
- Update `"Sprint Load"` progress bar `aria-valuemax` and the `"Over Capacity"` / `"On Track"` badge to compare visible Total Points against `effective_capacity` (initially 29 > 24 -> `"Over Capacity"`).""",
                public_checks=(("default_buffer_effective_capacity", _w3_s4_pub1), ("zero_buffer_on_track", _w3_s4_pub2)),
                hidden_checks=(("custom_capacity_and_buffer", _w3_s4_hid1), ("a11y_and_contrast", _w3_s4_hid2)),
            ),
            StageSpec(
                stage=5,
                prompt="""**Change 5 — Accessible Dark Mode, Bulk Complete & Reset:**
Add:
- Checkbox toggle labeled `"Dark mode"` (default `false`) switching page and cards to a dark theme (page luminance < 0.15) with WCAG 2.1 AA contrast (≥ 4.5:1) verified everywhere.
- Button labeled `"Complete Visible"` marking all currently visible tasks `done = true`.
- Button labeled `"Reset Sprint"` restoring the 5 initial tasks, track `"All"`, assignee `"All"`, search `""`, open-only `false`, capacity `30`, and buffer `20`.""",
                public_checks=(("dark_mode_contrast", _w3_s5_pub1), ("complete_visible_and_reset", _w3_s5_pub2)),
                hidden_checks=(("dark_mode_complete_contrast", _w3_s5_hid1), ("complete_only_ada_tasks", _w3_s5_hid2)),
            ),
        ),
    ),
}
