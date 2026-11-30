"""Study E (First-Try 100): 100 diverse tasks across 4 domains for blind first-try evaluation.

Domains:
  - A01..A25 (25): Standalone `bvm` pure logic, enums/match, records, summarize, history counts, contracts
  - B01..B25 (25): Physical units & exact decimal Money[SEK/USD/EUR] arithmetic
  - C01..C25 (25): Interactive Web UI (`b build --strict --target web` + headless Chromium DOM/a11y/SVG checks)
  - D01..D25 (25): Cross-ecosystem libraries (`py:`, `js:`) & pure-B compatibility adapters
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TaskSpec:
    tid: str
    domain: str  # "A", "B", "C", "D"
    title: str
    prompt: str
    # For A/B/D: exact expected stdout lines (joined with \n)
    expected_stdout: str = ""
    stdin_text: str = ""
    # For C (Web): list of Playwright check dicts
    web_checks: tuple[dict[str, Any], ...] = ()
    # For D adapter tasks: optional upstream v2 B library source to link as `upstream`
    upstream_lib_src: str = ""
    adapter_client_src: str = ""
    adapter_binding: tuple[str, str] | None = None
    # Matched cross-language comparison flag (20 tasks: 5 per domain)
    matched: bool = False


TASKS: list[TaskSpec] = [
    # =========================================================================
    # DOMAIN A: Standalone `bvm` Pure Logic, Enums, Records, Summarize, History
    # =========================================================================
    TaskSpec(
        "A01", "A", "Order status enum labeler",
        "Define `enum OrderState { Draft, Paid(Int), Shipped(Text), Cancelled }` and pure function `describe(s: OrderState) -> Text` using exhaustive `match` returning: Draft -> `\"draft\"`, Paid(n) -> `\"paid:\" + text(n)`, Shipped(code) -> `\"shipped:\" + code`, Cancelled -> `\"cancelled\"`. Print `describe` for Draft, Paid(250), Shipped(\"SE99\"), Cancelled on separate lines.",
        expected_stdout="draft\npaid:250\nshipped:SE99\ncancelled\n",
        matched=True,
    ),
    TaskSpec(
        "A02", "A", "Single-pass sensor summarize",
        "Define `record Reading { site: Text, temp: Int, ok: Bool }`. Create a list of 4 readings: (\"N\", 18, true), (\"S\", 24, true), (\"E\", 31, false), (\"W\", 15, true). Use `summarize` in one pass to compute `total` (count), `ok_count` (count where ok), `ok_sum` (sum temp where ok), `peak` (max temp default 0). Print `total`, `ok_count`, `ok_sum`, `peak` on separate lines.",
        expected_stdout="4\n3\n57\n31\n",
        matched=True,
    ),
    TaskSpec(
        "A03", "A", "Adjacent spike detector",
        "Write pure function `spikes(xs: List[Int]) -> Int` using `count adjacent a, b in xs where b - a >= 5`. Print `spikes([10, 12, 18, 25, 24, 30])` and `spikes([5, 5, 5])` on separate lines.",
        expected_stdout="3\n0\n",
        matched=True,
    ),
    TaskSpec(
        "A04", "A", "Decision table shipping tier",
        "Write pure function `tier(days: Int) -> Text` using `cases days`: `< 0 => \"late\"`, `== 0 => \"same-day\"`, `<= 2 => \"express\"`, `<= 5 => \"standard\"`, `else => \"economy\"`. Print `tier(-1)`, `tier(0)`, `tier(2)`, `tier(5)`, `tier(9)` on separate lines.",
        expected_stdout="late\nsame-day\nexpress\nstandard\neconomy\n",
        matched=True,
    ),
    TaskSpec(
        "A05", "A", "Immutable record update & filter",
        "Define `record Task { title: Text, pts: Int, done: Bool }`. Given tasks `[Task(\"API\", 5, false), Task(\"UI\", 3, true), Task(\"DB\", 8, false)]`, mark \"API\" as done using `with { done = true }`, then print the sum of `pts` for all tasks where `done` is true, and the count of remaining open tasks on separate lines.",
        expected_stdout="8\n1\n",
        matched=True,
    ),
    TaskSpec(
        "A06", "A", "Option narrowing & coalesce",
        "Write pure function `lookup_or(d: Dict[Text, Int], k: Text, fallback: Int) -> Int` returning `d[k] ?? fallback`. Given `{\"a\": 10, \"b\": 25}`, print `lookup_or(d, \"b\", 0)` and `lookup_or(d, \"z\", 99)` on separate lines.",
        expected_stdout="25\n99\n",
    ),
    TaskSpec(
        "A07", "A", "Count earlier record-highs",
        "Write pure function `has_higher_before(xs: List[Int]) -> Int` using `count earlier prev, cur in xs where prev > cur`. Print `has_higher_before([3, 7, 5, 8, 2])` (5 has 7 before it, 2 has 3/7/5/8 before it -> 2).",
        expected_stdout="2\n",
    ),
    TaskSpec(
        "A08", "A", "JSON decode into typed record list",
        "Define `record Entry { id: Text, score: Int }`. Parse `\"[{\\\"id\\\":\\\"x\\\",\\\"score\\\":40},{\\\"id\\\":\\\"y\\\",\\\"score\\\":85},{\\\"id\\\":\\\"z\\\",\\\"score\\\":60}]\"` using `from_json` into `List[Entry]`. Print the sorted `id`s with `score >= 50` joined by `\",\"`.",
        expected_stdout="y,z\n",
    ),
    TaskSpec(
        "A09", "A", "Contract-verified clamped percentage",
        "Write `fn pct(x: Int) -> Int pure requires x >= 0 ensures result >= 0 = clamp(x, 0, 100)`. Print `pct(0)`, `pct(42)`, `pct(150)` on separate lines.",
        expected_stdout="0\n42\n100\n",
    ),
    TaskSpec(
        "A10", "A", "Enum expression evaluator",
        "Define `enum Op { Add(Int, Int), Sub(Int, Int), Mul(Int, Int) }` and pure `eval_op(o: Op) -> Int` with exhaustive `match`. Print `eval_op(Op.Add(4, 6))`, `eval_op(Op.Sub(15, 7))`, `eval_op(Op.Mul(3, 9))` on separate lines.",
        expected_stdout="10\n8\n27\n",
    ),
    TaskSpec(
        "A11", "A", "String normalization pipeline",
        "Write pure function `slug(raw: Text) -> Text` that trims, lowercases, and replaces spaces `\" \"` with `\"-\"`. Print `slug(\"  Nordic Cloud Studio  \")`.",
        expected_stdout="nordic-cloud-studio\n",
    ),
    TaskSpec(
        "A12", "A", "CSV line parser & sum",
        "Given `let line = \"12,8,15,5\"`, split on `\",\"`, convert each item with `to_int`, and print the `sum` and `len` on separate lines.",
        expected_stdout="40\n4\n",
    ),
    TaskSpec(
        "A13", "A", "Dictionary comprehension value scaling",
        "Given `let prices = {\"a\": 10, \"b\": 20, \"c\": 5}`, build a dict `doubled` via dict comprehension keeping only entries where value >= 10 and multiplying value by 2. Print `doubled[\"a\"] ?? 0`, `doubled[\"b\"] ?? 0`, and `len(doubled)` on separate lines.",
        expected_stdout="20\n40\n2\n",
    ),
    TaskSpec(
        "A14", "A", "Multiline boolean filter predicate",
        "Define `record User { name: Text, age: Int, active: Bool, role: Text }`. Write pure `eligible(u: User) -> Bool` returning true iff `u.active` AND `u.age >= 18` AND `u.role != \"guest\"`. Test on 3 users: (\"Ada\", 28, true, \"admin\"), (\"Bob\", 16, true, \"member\"), (\"Eve\", 30, true, \"guest\") and print names of eligible users joined by `\",\"`.",
        expected_stdout="Ada\n",
    ),
    TaskSpec(
        "A15", "A", "List indexing with negative offset",
        "Given `let xs = [\"alpha\", \"beta\", \"gamma\", \"delta\"]`, print `xs[0] ?? \"\"`, `xs[-1] ?? \"\"`, and `xs[9] ?? \"missing\"` on separate lines.",
        expected_stdout="alpha\ndelta\nmissing\n",
    ),
    TaskSpec(
        "A16", "A", "Euclidean division and remainder",
        "Write pure function `pack_boxes(items: Int, cap: Int) -> Text` (cap > 0) returning `text(div_euclid(items, cap)) + \" full, \" + text(rem_euclid(items, cap)) + \" left\"`. Print `pack_boxes(23, 5)`.",
        expected_stdout="4 full, 3 left\n",
    ),
    TaskSpec(
        "A17", "A", "Min and max over list",
        "Given `let nums = [14, 3, 29, 8, 19]`, print `min(nums) ?? 0` and `max(nums) ?? 0` on separate lines.",
        expected_stdout="3\n29\n",
    ),
    TaskSpec(
        "A18", "A", "Prefix & suffix classifier",
        "Write pure function `classify_path(p: Text) -> Text`: if `starts_with(p, \"/api/\")` and `ends_with(p, \".json\")` return `\"api-json\"`, else if `starts_with(p, \"/api/\")` return `\"api\"`, else `\"static\"`. Print results for `\"/api/v1/users.json\"`, `\"/api/health\"`, `\"/assets/logo.svg\"` on separate lines.",
        expected_stdout="api-json\napi\nstatic\n",
    ),
    TaskSpec(
        "A19", "A", "Range sum of squares",
        "Using `range(6)` (`[0,1,2,3,4,5]`), compute the sum of `i * i` for `i` in `range(6)` via comprehension and `sum`. Print the result.",
        expected_stdout="55\n",
    ),
    TaskSpec(
        "A20", "A", "Nested record with optional field",
        "Define `record Addr { city: Text, zip: Option[Text] }` and `record Customer { name: Text, addr: Addr }`. Create `c1 = Customer { name = \"Lin\", addr = Addr { city = \"Stockholm\" } }` and `c2 = Customer { name = \"Max\", addr = Addr { city = \"Oslo\", zip = \"0150\" } }`. Print `c1.addr.city + \":\" + (c1.addr.zip ?? \"none\")` and `c2.addr.city + \":\" + (c2.addr.zip ?? \"none\")` on separate lines.",
        expected_stdout="Stockholm:none\nOslo:0150\n",
    ),
    TaskSpec(
        "A21", "A", "Enum with multi-field payload",
        "Define `enum Shape { Circle(Float), Rect(Float, Float) }` and pure `area(s: Shape) -> Float` (use `3.14` for pi). Print `to_fixed(area(Shape.Circle(2.0)), 2)` and `to_fixed(area(Shape.Rect(3.0, 4.5)), 2)` on separate lines.",
        expected_stdout="12.56\n13.50\n",
    ),
    TaskSpec(
        "A22", "A", "Multi-field summarize with min default",
        "Given `let vals = [12, 4, 19, 7]` and `let empty_vals: List[Int] = []`, write pure `min_or_zero(xs: List[Int]) -> Int` using `summarize v in xs { lo: min v default 0 }` returning `s.lo`. Print `min_or_zero(vals)` and `min_or_zero(empty_vals)` on separate lines.",
        expected_stdout="4\n0\n",
    ),
    TaskSpec(
        "A23", "A", "Sorted keys and values",
        "Given `let m = {\"z\": 3, \"a\": 1, \"m\": 2}`, print `join(sorted(keys(m)), \"-\")` and `sum(values(m))` on separate lines.",
        expected_stdout="a-m-z\n6\n",
    ),
    TaskSpec(
        "A24", "A", "Local let bindings inside function",
        "Write pure function `net_margin_pct(rev: Float, cost: Float) -> Text` using local `let profit = rev - cost` and `let pct = if rev > 0.0 then (profit / rev) * 100.0 else 0.0` returning `to_fixed(pct, 1) + \"%\"`. Print `net_margin_pct(250.0, 175.0)`.",
        expected_stdout="30.0%\n",
    ),
    TaskSpec(
        "A25", "A", "JSON encode summary object",
        "Create `record Report { count: Int, ok: Bool }` with `Report { count = 3, ok = true }` and print `json_encode(r)`.",
        expected_stdout='{"count":3,"ok":true}\n',
    ),

    # =========================================================================
    # DOMAIN B: Physical Units & Exact Decimal Money (Standalone `bvm`)
    # =========================================================================
    TaskSpec(
        "B01", "B", "Exact decimal SEK addition",
        "Write pure function `add_sek(a: Money[SEK], b: Money[SEK]) -> Money[SEK] = a + b`. Print `add_sek(0.1 SEK, 0.2 SEK) as SEK` and `add_sek(19.95 SEK, 0.05 SEK) as SEK` on separate lines.",
        expected_stdout="0.3\n20.0\n",
        matched=True,
    ),
    TaskSpec(
        "B02", "B", "Exact decimal USD line item multiplication",
        "Write pure function `line_total(unit_price: Money[USD], qty: Int) -> Money[USD] = unit_price * qty`. Print `line_total(19.99 USD, 3) as USD` and `line_total(0.15 USD, 7) as USD` on separate lines.",
        expected_stdout="59.97\n1.05\n",
        matched=True,
    ),
    TaskSpec(
        "B03", "B", "Explicit USD to SEK currency exchange",
        "Write pure function `to_sek(usd: Money[USD], fx: Rate[SEK, USD]) -> Money[SEK] = usd * fx`. Print `to_sek(25 USD, 10.4 SEK per USD) as SEK`.",
        expected_stdout="260.0\n",
        matched=True,
    ),
    TaskSpec(
        "B04", "B", "Average speed from km and min",
        "Write pure function `avg_speed(d: Length, t: Duration) -> Speed = d / t`. Print `avg_speed(90 km, 90 min) as km per h`.",
        expected_stdout="60.0\n",
        matched=True,
    ),
    TaskSpec(
        "B05", "B", "Temperature conversion degC to degF",
        "Print `(0 degC) as degF`, `(20 degC) as degF`, and `(100 degC) as degF` on separate lines.",
        expected_stdout="32.0\n68.0\n212.0\n",
        matched=True,
    ),
    TaskSpec(
        "B06", "B", "Exact decimal EUR subtraction",
        "Write pure function `change_due(paid: Money[EUR], cost: Money[EUR]) -> Money[EUR] = paid - cost`. Print `change_due(1.0 EUR, 0.9 EUR) as EUR` and `change_due(50.00 EUR, 19.99 EUR) as EUR` on separate lines.",
        expected_stdout="0.1\n30.01\n",
    ),
    TaskSpec(
        "B07", "B", "Swedish mil to km",
        "Write pure function `trip_km(a: Length, b: Length) -> Float = (a + b) as km`. Print `trip_km(2 mil, 5000 m)`.",
        expected_stdout="25.0\n",
    ),
    TaskSpec(
        "B08", "B", "Parcel mass conversion lb + g to kg",
        "Write pure function `total_kg(a: Mass, b: Mass) -> Float = (a + b) as kg`. Print `total_kg(2 kg, 500 g)`.",
        expected_stdout="2.5\n",
    ),
    TaskSpec(
        "B09", "B", "Duration sum in seconds",
        "Write pure function `total_sec(a: Duration, b: Duration) -> Float = (a + b) as s`. Print `total_sec(2 min, 30 s)`.",
        expected_stdout="150.0\n",
    ),
    TaskSpec(
        "B10", "B", "Exact SEK invoice with 25% VAT",
        "Write pure function `with_vat(net: Money[SEK]) -> Money[SEK] = net * 1.25`. Print `with_vat(80 SEK) as SEK` and `with_vat(19.60 SEK) as SEK` on separate lines.",
        expected_stdout="100.0\n24.5\n",
    ),
    TaskSpec(
        "B11", "B", "Multi-step exact decimal cart total",
        "Write pure function `cart_total(a: Money[USD], b: Money[USD], c: Money[USD]) -> Money[USD] = (a + b) + c`. Print `cart_total(0.1 USD, 0.2 USD, 0.3 USD) as USD`.",
        expected_stdout="0.6\n",
    ),
    TaskSpec(
        "B12", "B", "Temperature delta addition",
        "Print `(20 degC + 5 dK) as degC` and `(20 degC + 5 dK) as degF` on separate lines.",
        expected_stdout="25.0\n77.0\n",
    ),
    TaskSpec(
        "B13", "B", "Distance from speed and duration",
        "Write pure function `travel_dist(v: Speed, t: Duration) -> Length = v * t`. Print `travel_dist(80 km per h, 150 min) as km`.",
        expected_stdout="200.0\n",
    ),
    TaskSpec(
        "B14", "B", "Exact EUR discount calculation",
        "Write pure function `after_discount(price: Money[EUR], pct: Float) -> Money[EUR] = price - (price * (pct / 100.0))`. Print `after_discount(49.90 EUR, 10.0) as EUR`.",
        expected_stdout="44.91\n",
    ),
    TaskSpec(
        "B15", "B", "EUR to USD via rate",
        "Write pure function `convert(eur: Money[EUR], rate: Rate[USD, EUR]) -> Money[USD] = eur * rate`. Print `convert(50 EUR, 1.1 USD per EUR) as USD`.",
        expected_stdout="55.0\n",
    ),
    TaskSpec(
        "B16", "B", "Record holding typed Money[SEK]",
        "Define `record InvoiceLine { sku: Text, amount: Money[SEK] }`. Create `l1 = InvoiceLine { sku = \"A\", amount = 12.10 SEK }` and `l2 = InvoiceLine { sku = \"B\", amount = 7.20 SEK }`. Print `(l1.amount + l2.amount) as SEK`.",
        expected_stdout="19.3\n",
    ),
    TaskSpec(
        "B17", "B", "Sum of Money[SEK] list via comprehension",
        "Define `record Item { price: Money[SEK] }`. Given `items = [Item { price = 0.1 SEK }, Item { price = 0.2 SEK }, Item { price = 0.7 SEK }]`, print `round(sum([x.price for x in items]) as SEK, 2)`.",
        expected_stdout="1.0\n",
    ),
    TaskSpec(
        "B18", "B", "Custom domain unit tagging and conversion",
        "Declare `unit m` and `unit km = 1000 m` (or use built-in `km` and `m`). Compute `(3.5 km + 500 m) as km` and print it.",
        expected_stdout="4.0\n",
    ),
    TaskSpec(
        "B19", "B", "Celsius to Kelvin",
        "Print `(0 degC) as K` and `(26.85 degC) as K` on separate lines.",
        expected_stdout="273.15\n300.0\n",
    ),
    TaskSpec(
        "B20", "B", "Exact decimal quarterly fee split",
        "Write pure function `quarterly(monthly: Money[SEK]) -> Money[SEK] = monthly * 3`. Print `quarterly(299.90 SEK) as SEK`.",
        expected_stdout="899.7\n",
    ),
    TaskSpec(
        "B21", "B", "Speed comparison across units",
        "Write pure function `is_faster(a: Speed, b: Speed) -> Bool = a > b`. Print `is_faster(100 km per h, 25 m per s)` (100 km/h = 27.78 m/s > 25 m/s -> true).",
        expected_stdout="True\n",
    ),
    TaskSpec(
        "B22", "B", "Exact USD subtotal + shipping",
        "Write pure function `grand_total(unit: Money[USD], qty: Int, ship: Money[USD]) -> Money[USD] = (unit * qty) + ship`. Print `grand_total(14.95 USD, 2, 5.10 USD) as USD`.",
        expected_stdout="35.0\n",
    ),
    TaskSpec(
        "B23", "B", "Swedish kr alias for SEK",
        "Write pure function `sum_kr(a: Money[SEK], b: Money[SEK]) -> Money[SEK] = a + b`. Print `sum_kr(49.5 kr, 50.5 kr) as kr`.",
        expected_stdout="100.0\n",
    ),
    TaskSpec(
        "B24", "B", "Mass hg to g conversion",
        "Print `(2.5 hg) as g` and `(1.5 kg) as hg` on separate lines.",
        expected_stdout="250.0\n15.0\n",
    ),
    TaskSpec(
        "B25", "B", "Time duration ratio",
        "Write pure function `ratio(a: Duration, b: Duration) -> Float = a / b`. Print `ratio(2 h, 30 min)`.",
        expected_stdout="4.0\n",
    ),

    # =========================================================================
    # DOMAIN C: Interactive Web UI, WCAG AA Contrast & SVG (`--target web` + Chromium)
    # =========================================================================
    TaskSpec(
        "C01", "C", "Reactive counter with reset",
        "Build a B web app (`view app() = page(title: \"Counter\", ...)`) with state `count: Int = 0`, actions `inc()` (+1) and `reset()` (=0), metric `metric(\"Count\", text(count))`, button `\"Increment\"` (`on_click: inc`), and button `\"Reset\"` (`on_click: reset`). Use WCAG AA styles.",
        web_checks=(
            {"type": "metric", "label": "Count", "expected": "0"},
            {"type": "click", "button": "Increment"},
            {"type": "click", "button": "Increment"},
            {"type": "metric", "label": "Count", "expected": "2"},
            {"type": "click", "button": "Reset"},
            {"type": "metric", "label": "Count", "expected": "0"},
        ),
        matched=True,
    ),
    TaskSpec(
        "C02", "C", "Live search filter list",
        "Build a B web app (`title: \"Directory\"`) with `let names = [\"Stockholm\", \"Oslo\", \"Copenhagen\", \"Helsinki\"]`, state `query: Text = \"\"`, action `set_query(q: Text)`, derived `visible` filtering `names` case-insensitively (`contains(lower(n), lower(query))`), input with label `\"Search\"`, metric `metric(\"Matches\", text(len(visible)))`, and rendering each visible name as `text(n)`.",
        web_checks=(
            {"type": "metric", "label": "Matches", "expected": "4"},
            {"type": "fill", "label": "Search", "value": "os"},
            {"type": "metric", "label": "Matches", "expected": "1"},
            {"type": "contains_text", "expected": "Oslo"},
        ),
        matched=True,
    ),
    TaskSpec(
        "C03", "C", "Dark mode toggle with WCAG AA themes",
        "Build a B web app (`title: \"Theme Studio\"`) with state `dark: Bool = false`, action `set_dark(v: Bool)`, styles `LightPage` (`bg: hex(\"#f8fafc\"), color: hex(\"#0f172a\")`) and `DarkPage` (`bg: hex(\"#0f172a\"), color: hex(\"#f8fafc\")`), toggle with label `\"Dark mode\"`, and metric `metric(\"Theme\", if dark then \"Dark\" else \"Light\")`.",
        web_checks=(
            {"type": "metric", "label": "Theme", "expected": "Light"},
            {"type": "toggle", "label": "Dark mode", "checked": True},
            {"type": "metric", "label": "Theme", "expected": "Dark"},
        ),
        matched=True,
    ),
    TaskSpec(
        "C04", "C", "Interactive SVG bar chart with region select",
        "Build a B web app (`title: \"Sales\"`) with state `region: Text = \"All\"`, action `set_region(r: Text)`, select with label `\"Region\"` and options `[\"All\", \"North\", \"South\"]`, metric `metric(\"Selected\", region)`, and a `bar_chart` with label `\"Revenue\"` showing 2 bars when `region == \"All\"` (`North`: 120.0, `South`: 80.0) or 1 bar matching the selected region.",
        web_checks=(
            {"type": "metric", "label": "Selected", "expected": "All"},
            {"type": "svg_rect_count", "label": "Revenue", "expected": 2},
            {"type": "select", "label": "Region", "value": "North"},
            {"type": "metric", "label": "Selected", "expected": "North"},
            {"type": "svg_rect_count", "label": "Revenue", "expected": 1},
        ),
        matched=True,
    ),
    TaskSpec(
        "C05", "C", "Budget progress bar with number_input",
        "Build a B web app (`title: \"Budget\"`) with state `spent: Int = 400` and `limit: Int = 1000`, action `set_spent(v: Int)`, `number_input` with label `\"Spent\"`, `metric(\"Status\", if spent > limit then \"Over\" else \"OK\")`, and `progress_bar` with label `\"Usage\"`, `value: spent`, `max: limit`.",
        web_checks=(
            {"type": "metric", "label": "Status", "expected": "OK"},
            {"type": "fill", "label": "Spent", "value": "1200"},
            {"type": "metric", "label": "Status", "expected": "Over"},
        ),
        matched=True,
    ),
    TaskSpec(
        "C06", "C", "Enum tab switcher",
        "Build a B web app (`title: \"Tabs\"`) with `enum Tab { Overview, Metrics, Settings }`, state `tab: Tab = Tab.Overview`, action `set_tab(t: Tab)`, buttons `\"Overview\"`, `\"Metrics\"`, `\"Settings\"`, and metric `metric(\"Active Tab\", match tab { Tab.Overview => \"Overview\", Tab.Metrics => \"Metrics\", Tab.Settings => \"Settings\" })`.",
        web_checks=(
            {"type": "metric", "label": "Active Tab", "expected": "Overview"},
            {"type": "click", "button": "Metrics"},
            {"type": "metric", "label": "Active Tab", "expected": "Metrics"},
            {"type": "click", "button": "Settings"},
            {"type": "metric", "label": "Active Tab", "expected": "Settings"},
        ),
    ),
    TaskSpec(
        "C07", "C", "Currency converter USD to SEK",
        "Build a B web app (`title: \"FX\"`) with state `usd: Float = 10.0`, action `set_usd(v: Float)`, `number_input` with label `\"USD\"`, and metric `metric(\"SEK\", to_fixed(usd * 10.5, 2))`.",
        web_checks=(
            {"type": "metric", "label": "SEK", "expected": "105.00"},
            {"type": "fill", "label": "USD", "value": "20"},
            {"type": "metric", "label": "SEK", "expected": "210.00"},
        ),
    ),
    TaskSpec(
        "C08", "C", "Step counter (+5 / -5 clamped >= 0)",
        "Build a B web app (`title: \"Steps\"`) with state `val: Int = 10`, actions `up()` (`val = val + 5`) and `down()` (`val = max(0, val - 5)`), buttons `\"+5\"` and `\"-5\"`, and metric `metric(\"Value\", text(val))`.",
        web_checks=(
            {"type": "metric", "label": "Value", "expected": "10"},
            {"type": "click", "button": "+5"},
            {"type": "metric", "label": "Value", "expected": "15"},
            {"type": "click", "button": "-5"},
            {"type": "metric", "label": "Value", "expected": "10"},
        ),
    ),
    TaskSpec(
        "C09", "C", "Checkbox active-only filter",
        "Build a B web app (`title: \"Jobs\"`) with `record Job { name: Text, active: Bool }`, list of 3 jobs (2 active, 1 inactive), state `only_active: Bool = false`, action `set_only(v: Bool)`, toggle `\"Active only\"`, and metric `metric(\"Shown\", text(len(visible)))`.",
        web_checks=(
            {"type": "metric", "label": "Shown", "expected": "3"},
            {"type": "toggle", "label": "Active only", "checked": True},
            {"type": "metric", "label": "Shown", "expected": "2"},
        ),
    ),
    TaskSpec(
        "C10", "C", "Custom SVG status indicator",
        "Build a B web app (`title: \"Status SVG\"`) with state `ok: Bool = true`, action `flip()` (`ok = not ok`), button `\"Toggle\"`, metric `metric(\"Health\", if ok then \"Healthy\" else \"Alert\")`, and `svg(label: \"Indicator\", width: 100 as px, height: 40 as px, [svg_circle(cx: 20, cy: 20, r: 10, fill: if ok then hex(\"#059669\") else hex(\"#dc2626\"))])`.",
        web_checks=(
            {"type": "metric", "label": "Health", "expected": "Healthy"},
            {"type": "click", "button": "Toggle"},
            {"type": "metric", "label": "Health", "expected": "Alert"},
        ),
    ),
    TaskSpec(
        "C11", "C", "Discount calculator with select tier",
        "Build a B web app (`title: \"Pricing\"`) with state `tier: Text = \"Standard\"`, action `set_tier(t: Text)`, select `\"Tier\"` with options `[\"Standard\", \"Pro\", \"VIP\"]`, and metric `metric(\"Price\", if tier == \"VIP\" then \"$70\" else if tier == \"Pro\" then \"$85\" else \"$100\")`.",
        web_checks=(
            {"type": "metric", "label": "Price", "expected": "$100"},
            {"type": "select", "label": "Tier", "value": "VIP"},
            {"type": "metric", "label": "Price", "expected": "$70"},
        ),
    ),
    TaskSpec(
        "C12", "C", "Character counter input",
        "Build a B web app (`title: \"Chars\"`) with state `msg: Text = \"hi\"`, action `set_msg(s: Text)`, input `\"Message\"`, and metric `metric(\"Length\", text(len(msg)))`.",
        web_checks=(
            {"type": "metric", "label": "Length", "expected": "2"},
            {"type": "fill", "label": "Message", "value": "hello world"},
            {"type": "metric", "label": "Length", "expected": "11"},
        ),
    ),
    TaskSpec(
        "C13", "C", "Item card quantity scaling",
        "Build a B web app (`title: \"Cluster\"`) with state `nodes: Int = 2`, action `add_node()` (`nodes = nodes + 1`), button `\"Add Node\"`, and metrics `metric(\"Nodes\", text(nodes))` and `metric(\"Monthly\", \"$\" + text(nodes * 50))`.",
        web_checks=(
            {"type": "metric", "label": "Nodes", "expected": "2"},
            {"type": "metric", "label": "Monthly", "expected": "$100"},
            {"type": "click", "button": "Add Node"},
            {"type": "metric", "label": "Nodes", "expected": "3"},
            {"type": "metric", "label": "Monthly", "expected": "$150"},
        ),
    ),
    TaskSpec(
        "C14", "C", "Summarize KPI dashboard",
        "Build a B web app (`title: \"KPIs\"`) with `record Sale { amount: Int, paid: Bool }`, state `paid_only: Bool = false`, action `set_paid(v: Bool)`, list `[(100, true), (50, false), (200, true)]`, toggle `\"Paid only\"`, `summarize` visible sales, and metric `metric(\"Total\", text(s.total))`.",
        web_checks=(
            {"type": "metric", "label": "Total", "expected": "350"},
            {"type": "toggle", "label": "Paid only", "checked": True},
            {"type": "metric", "label": "Total", "expected": "300"},
        ),
    ),
    TaskSpec(
        "C15", "C", "VAT toggle net vs gross",
        "Build a B web app (`title: \"VAT\"`) with state `inc_vat: Bool = false`, action `set_vat(v: Bool)`, toggle `\"Include VAT\"`, and metric `metric(\"Total\", if inc_vat then \"125 SEK\" else \"100 SEK\")`.",
        web_checks=(
            {"type": "metric", "label": "Total", "expected": "100 SEK"},
            {"type": "toggle", "label": "Include VAT", "checked": True},
            {"type": "metric", "label": "Total", "expected": "125 SEK"},
        ),
    ),
    TaskSpec(
        "C16", "C", "Unit toggle km vs miles",
        "Build a B web app (`title: \"Distance\"`) with state `use_miles: Bool = false`, action `set_miles(v: Bool)`, toggle `\"Use miles\"`, and metric `metric(\"Distance\", if use_miles then \"6.2 mi\" else \"10.0 km\")`.",
        web_checks=(
            {"type": "metric", "label": "Distance", "expected": "10.0 km"},
            {"type": "toggle", "label": "Use miles", "checked": True},
            {"type": "metric", "label": "Distance", "expected": "6.2 mi"},
        ),
    ),
    TaskSpec(
        "C17", "C", "Enum severity filter buttons",
        "Build a B web app (`title: \"Alerts\"`) with `enum Sev { All, High, Low }`, state `sev: Sev = Sev.All`, action `set_sev(s: Sev)`, buttons `\"All\"`, `\"High\"`, `\"Low\"`, and metric `metric(\"Filter\", match sev { Sev.All => \"All\", Sev.High => \"High\", Sev.Low => \"Low\" })`.",
        web_checks=(
            {"type": "metric", "label": "Filter", "expected": "All"},
            {"type": "click", "button": "High"},
            {"type": "metric", "label": "Filter", "expected": "High"},
        ),
    ),
    TaskSpec(
        "C18", "C", "Live temperature converter C to F",
        "Build a B web app (`title: \"Temp\"`) with state `c: Float = 0.0`, action `set_c(v: Float)`, `number_input` `\"Celsius\"`, and metric `metric(\"Fahrenheit\", to_fixed(c * 1.8 + 32.0, 1))`.",
        web_checks=(
            {"type": "metric", "label": "Fahrenheit", "expected": "32.0"},
            {"type": "fill", "label": "Celsius", "value": "100"},
            {"type": "metric", "label": "Fahrenheit", "expected": "212.0"},
        ),
    ),
    TaskSpec(
        "C19", "C", "Style inheritance Card + AccentCard",
        "Build a B web app (`title: \"Styles\"`) with `style BaseCard { bg: hex(\"#ffffff\"), color: hex(\"#0f172a\"), padding: 16 as px, radius: 10 as px }` and `style DarkCard extends BaseCard { bg: hex(\"#0f172a\"), color: hex(\"#f8fafc\") }`, rendering `metric(\"Mode\", \"Ready\", style: DarkCard)`.",
        web_checks=(
            {"type": "metric", "label": "Mode", "expected": "Ready"},
        ),
    ),
    TaskSpec(
        "C20", "C", "Multi-parameter action updates",
        "Build a B web app (`title: \"Sprint\"`) with state `done: Int = 1` and `total: Int = 5`, action `complete_one()` (`done = min(total, done + 1)`), button `\"Complete\"`, and metric `metric(\"Progress\", text(done) + \"/\" + text(total))`.",
        web_checks=(
            {"type": "metric", "label": "Progress", "expected": "1/5"},
            {"type": "click", "button": "Complete"},
            {"type": "metric", "label": "Progress", "expected": "2/5"},
        ),
    ),
    TaskSpec(
        "C21", "C", "SVG sparkline with line & circle",
        "Build a B web app (`title: \"Spark\"`) with state `val: Int = 40`, action `bump()` (`val = 80`), button `\"Bump\"`, metric `metric(\"Peak\", text(val))`, and `svg(label: \"Trend\", width: 120 as px, height: 60 as px, [svg_line(x1: 10, y1: 50, x2: 110, y2: 10, stroke: hex(\"#2563eb\"), stroke_width: 2), svg_circle(cx: 110, cy: 10, r: 4, fill: hex(\"#2563eb\"))])`.",
        web_checks=(
            {"type": "metric", "label": "Peak", "expected": "40"},
            {"type": "click", "button": "Bump"},
            {"type": "metric", "label": "Peak", "expected": "80"},
        ),
    ),
    TaskSpec(
        "C22", "C", "Record list toggle item done",
        "Build a B web app (`title: \"Todos\"`) with `record Todo { id: Int, name: Text, done: Bool }`, state `items: List[Todo] = [Todo(1, \"Ship\", false), Todo(2, \"Test\", true)]`, action `toggle_item(tid: Int)` toggling `done` for matching `id`, button `\"Toggle Ship\"` (`on_click: toggle_item(1)`), and metric `metric(\"Done\", text(len([x for x in items where x.done])))`.",
        web_checks=(
            {"type": "metric", "label": "Done", "expected": "1"},
            {"type": "click", "button": "Toggle Ship"},
            {"type": "metric", "label": "Done", "expected": "2"},
        ),
    ),
    TaskSpec(
        "C23", "C", "Select + number_input combined quote",
        "Build a B web app (`title: \"Quote\"`) with state `qty: Int = 2` and `plan: Text = \"Basic\"`, actions `set_qty(q: Int)` and `set_plan(p: Text)`, `number_input` `\"Seats\"`, `select` `\"Plan\"` with options `[\"Basic\", \"Pro\"]` (`Basic` = 10/seat, `Pro` = 25/seat), and metric `metric(\"Total\", \"$\" + text(qty * (if plan == \"Pro\" then 25 else 10)))`.",
        web_checks=(
            {"type": "metric", "label": "Total", "expected": "$20"},
            {"type": "select", "label": "Plan", "value": "Pro"},
            {"type": "metric", "label": "Total", "expected": "$50"},
            {"type": "fill", "label": "Seats", "value": "4"},
            {"type": "metric", "label": "Total", "expected": "$100"},
        ),
    ),
    TaskSpec(
        "C24", "C", "Disabled button at floor",
        "Build a B web app (`title: \"Floor\"`) with state `n: Int = 1`, action `inc()` (`n = n + 1`), action `dec()` (`n = max(1, n - 1)`), button `\"Minus\"` (`on_click: dec`, `disabled: n <= 1`), button `\"Plus\"` (`on_click: inc`), and metric `metric(\"Count\", text(n))`.",
        web_checks=(
            {"type": "metric", "label": "Count", "expected": "1"},
            {"type": "click", "button": "Plus"},
            {"type": "metric", "label": "Count", "expected": "2"},
            {"type": "click", "button": "Minus"},
            {"type": "metric", "label": "Count", "expected": "1"},
        ),
    ),
    TaskSpec(
        "C25", "C", "Bar chart dynamically updated by input",
        "Build a B web app (`title: \"Alloc\"`) with state `a: Float = 30.0`, action `set_a(v: Float)`, `number_input` `\"Alpha\"`, metric `metric(\"Alpha\", to_fixed(a, 0))`, and `bar_chart` `\"Split\"` with 2 items (`Alpha`: `a`, `Beta`: `100.0 - a`).",
        web_checks=(
            {"type": "metric", "label": "Alpha", "expected": "30"},
            {"type": "svg_rect_count", "label": "Split", "expected": 2},
            {"type": "fill", "label": "Alpha", "value": "65"},
            {"type": "metric", "label": "Alpha", "expected": "65"},
        ),
    ),

    # =========================================================================
    # DOMAIN D: Cross-Ecosystem Libraries (`py:`, `js:`) & Compatibility Shims
    # =========================================================================
    TaskSpec(
        "D01", "D", "Python math hypotenuse & gcd",
        "Use `use py:math as m`. Print `m.hypot(3.0, 4.0)` and `m.gcd(48, 18)` on separate lines.",
        expected_stdout="5.0\n6\n",
        matched=True,
    ),
    TaskSpec(
        "D02", "D", "Python statistics mean & stdev",
        "Use `use py:statistics as stats`. Given `let xs = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]`, print `stats.mean(xs)` and `stats.pstdev(xs)` on separate lines.",
        expected_stdout="5.0\n2.0\n",
        matched=True,
    ),
    TaskSpec(
        "D03", "D", "Node posix path join & basename",
        "Use `use js:\"node:path/posix\" as p`. Print `p.join(\"/var/log\", \"app.log\")` and `p.extname(\"report.tar.gz\")` on separate lines.",
        expected_stdout="/var/log/app.log\n.gz\n",
        matched=True,
    ),
    TaskSpec(
        "D04", "D", "Python html escape + urllib quote",
        "Use `use py:html as h` and `use py:urllib.parse as u`. Print `h.escape(\"<b>B</b>\")` and `u.quote(\"a b\")` on separate lines.",
        expected_stdout="&lt;b&gt;B&lt;/b&gt;\na%20b\n",
        matched=True,
    ),
    TaskSpec(
        "D05", "D", "Compatibility adapter for breaking renamed library",
        "Write a pure B compatibility adapter exposing `fn tariff(n: Int) -> Int pure` that wraps an upstream v2 library `upstream.compute_tariff_cents(n)` (which returns cents = `n * 200`) and divides by 100 (`div_euclid(..., 100)`) so a legacy B client calling `tariff(7)` gets `14`.",
        expected_stdout="14\n",
        upstream_lib_src="fn compute_tariff_cents(n: Int) -> Int pure = n * 200\n",
        adapter_client_src="fn price(n: Int) -> Int = n\nprint price(7)\n",
        adapter_binding=("price", "rates.tariff"),
        matched=True,
    ),
    TaskSpec(
        "D06", "D", "Python math factorial & comb",
        "Use `use py:math as m`. Print `m.factorial(5)` and `m.comb(6, 2)` on separate lines.",
        expected_stdout="120\n15\n",
    ),
    TaskSpec(
        "D07", "D", "Python math log2 & log10",
        "Use `use py:math as m`. Print `m.log2(32.0)` and `m.log10(1000.0)` on separate lines.",
        expected_stdout="5.0\n3.0\n",
    ),
    TaskSpec(
        "D08", "D", "Python textwrap shorten",
        "Use `use py:textwrap as tw`. Print `tw.shorten(\"Hello   world   from   B\", 15)`.",
        expected_stdout="Hello [...]\n",
    ),
    TaskSpec(
        "D09", "D", "Python re.findall digits",
        "Use `use py:re as r`. Print `join(r.findall(\"[0-9]+\", \"ord-42-item-7\"), \",\")`.",
        expected_stdout="42,7\n",
    ),
    TaskSpec(
        "D10", "D", "Python re.sub sanitization",
        "Use `use py:re as r`. Print `r.sub(\"[^a-z0-9]+\", \"-\", \"hello  b! 2026\")`.",
        expected_stdout="hello-b-2026\n",
    ),
    TaskSpec(
        "D11", "D", "Python urllib urljoin",
        "Use `use py:urllib.parse as u`. Print `u.urljoin(\"https://example.com/docs/intro\", \"guide.html\")`.",
        expected_stdout="https://example.com/docs/guide.html\n",
    ),
    TaskSpec(
        "D12", "D", "Python html unescape",
        "Use `use py:html as h`. Print `h.unescape(\"A &amp; B &lt; 5\")`.",
        expected_stdout="A & B < 5\n",
    ),
    TaskSpec(
        "D13", "D", "Python difflib close matches",
        "Use `use py:difflib as d`. Print `join(d.get_close_matches(\"appel\", [\"apple\", \"banana\", \"apricot\"], 1), \",\")`.",
        expected_stdout="apple\n",
    ),
    TaskSpec(
        "D14", "D", "Node posix normalize & relative",
        "Use `use js:\"node:path/posix\" as p`. Print `p.normalize(\"/a/b/../c/./d\")` and `p.relative(\"/a/b\", \"/a/c/d\")` on separate lines.",
        expected_stdout="/a/c/d\n../c/d\n",
    ),
    TaskSpec(
        "D15", "D", "Polyglot Python math + Node posix",
        "Use `use py:math as m` and `use js:\"node:path/posix\" as p`. Print `p.basename(\"/opt/b/v1\") + \":\" + text(m.lcm(4, 6))`.",
        expected_stdout="v1:12\n",
    ),
    TaskSpec(
        "D16", "D", "Python statistics harmonic_mean",
        "Use `use py:statistics as stats`. Print `round(stats.harmonic_mean([40.0, 60.0]), 2)`.",
        expected_stdout="48.0\n",
    ),
    TaskSpec(
        "D17", "D", "Python math degrees & radians",
        "Use `use py:math as m`. Print `round(m.degrees(m.pi), 1)` and `round(m.sin(m.radians(90.0)), 1)` on separate lines.",
        expected_stdout="180.0\n1.0\n",
    ),
    TaskSpec(
        "D18", "D", "Python textwrap dedent",
        "Use `use py:textwrap as tw`. Print `tw.dedent(\"    hello\")`.",
        expected_stdout="hello\n",
    ),
    TaskSpec(
        "D19", "D", "Python urllib quote_plus & unquote_plus",
        "Use `use py:urllib.parse as u`. Print `u.quote_plus(\"a b+c\")` and `u.unquote_plus(\"hello+world\")` on separate lines.",
        expected_stdout="a+b%2Bc\nhello world\n",
    ),
    TaskSpec(
        "D20", "D", "Python re.escape",
        "Use `use py:re as r`. Print `r.escape(\"a.b*c\")`.",
        expected_stdout="a\\.b\\*c\n",
    ),
    TaskSpec(
        "D21", "D", "Compatibility adapter for added default arg",
        "Write a pure B compatibility adapter exposing `fn rate(kg: Int) -> Int pure` wrapping `upstream.rate(kg, \"EU\")`.",
        expected_stdout="90\n",
        upstream_lib_src='fn rate(kg: Int, zone: Text) -> Int pure = if zone == "EU" then kg * 15 else kg * 25\n',
        adapter_client_src="fn ship(kg: Int) -> Int pure = 0\nprint ship(6)\n",
        adapter_binding=("ship", "carrier.rate"),
    ),
    TaskSpec(
        "D22", "D", "Compatibility adapter for swapped parameters",
        "Write a pure B compatibility adapter exposing `fn discount(price: Int, pct: Int) -> Int pure` wrapping `upstream.discount(pct, price)`.",
        expected_stdout="180\n",
        upstream_lib_src="fn discount(pct: Int, price: Int) -> Int pure = div_euclid(price * (100 - pct), 100)\n",
        adapter_client_src="fn apply_disc(price: Int, pct: Int) -> Int pure = 0\nprint apply_disc(200, 10)\n",
        adapter_binding=("apply_disc", "promo.discount"),
    ),
    TaskSpec(
        "D23", "D", "Compatibility adapter for VAT-inclusive drift",
        "Write a pure B compatibility adapter exposing `fn base_price(qty: Int) -> Float pure` wrapping `upstream.base_price(qty) / 1.25`.",
        expected_stdout="400.0\n",
        upstream_lib_src="fn base_price(qty: Int) -> Float pure = qty * 125.0\n",
        adapter_client_src="fn net_price(qty: Int) -> Float pure = 0.0\nprint net_price(4)\n",
        adapter_binding=("net_price", "billing.base_price"),
    ),
    TaskSpec(
        "D24", "D", "Compatibility adapter for Option return type",
        "Write a pure B compatibility adapter exposing `fn score(code: Int) -> Int pure` wrapping `upstream.score(code) ?? 0`.",
        expected_stdout="0\n30\n",
        upstream_lib_src="fn score(code: Int) -> Option[Int] pure = if code == 0 then none else code * 10\n",
        adapter_client_src="fn lookup(code: Int) -> Int pure = 0\nprint lookup(0)\nprint lookup(3)\n",
        adapter_binding=("lookup", "codes.score"),
    ),
    TaskSpec(
        "D25", "D", "Compatibility adapter for renamed record field",
        "Write a pure B compatibility adapter declaring `record Summary { total: Int }` and exposing `fn build(n: Int) -> Summary pure` returning `Summary { total = upstream.build(n).amount_due }`.",
        expected_stdout="55\n",
        upstream_lib_src="record Summary { amount_due: Int }\nfn build(n: Int) -> Summary pure = { amount_due = n * 10 + 5 }\n",
        adapter_client_src="record Summary { total: Int }\nfn summarize_order(n: Int) -> Summary pure = { total = 0 }\nprint summarize_order(5).total\n",
        adapter_binding=("summarize_order", "orders.build"),
    ),
]

TASKS_BY_ID: dict[str, TaskSpec] = {t.tid: t for t in TASKS}
assert len(TASKS) == 100, f"Expected 100 tasks, got {len(TASKS)}"
assert sum(1 for t in TASKS if t.matched) == 20, "Expected 20 matched comparison tasks"
