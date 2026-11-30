# B 0.37 Unified Language Guide

B is a statically typed, expression-oriented language compiled via BIR to standalone native executables (`bvm build`), Python/multi-ecosystem hosts (`b run`), Node.js (`--target js`), and standalone interactive web apps (`b build --strict --target web`).

## 1. Core Syntax & Types
- **No comments** (`#` is a syntax error). Top-level declarations are separated by newlines.
- Multiline expressions continue naturally inside `(...)`, `[...]`, or on lines starting with `then`, `else`, `and`, `or`, `|>`, `??`, `+`, `*`, `/`.
- **Types:** `Int`, `Float`, `Text`, `Bool`, `None`, `Option[T]`, `List[T]`, `Dict[Text, T]`, nominal `record`, `enum`, physical units (`Length`, `Duration`, `Speed`, `Mass`, `Money[SEK]`, `Money[USD]`, `Money[EUR]`, `Rate[SEK, USD]`), `Color`, `Style`, `View`.
- **Bindings & functions:**
  ```bee
  let x: Int = 10
  fn add(a: Int, b: Int) -> Int pure requires a >= 0 ensures result >= b =
      let s = a + b
      s
  ```
- **Conditionals & optionals:** `if cond then a else b` (always requires `else`). `opt ?? fallback`. After `if x != none then ...`, `x` narrows to its inner type. `xs[0]` and `d["k"]` return `Option[...]`.
- **Records:** `record Item { name: Text, price: Float }`. Build: `Item { name = "A", price = 2.0 }` or `Item("A", 2.0)` or structural `record { label: "A", value: 2.0 }`. Update: `item with { price = 3.0 }`. Read: `item.price`.
- **Sum types & exhaustive `match`:**
  ```bee
  enum Status { Open, Blocked(Text), Done(Int) }
  fn label(s: Status) -> Text pure = match s {
      Status.Open => "open",
      Status.Blocked(why) => "blocked: " + why,
      Status.Done(n) => "done #" + text(n)
  }
  ```
  Every variant MUST be handled (`E_EXHAUSTIVE`).
- **Decision tables:** `cases n { < 0 => "neg"; == 0 => "zero"; else => "pos" }`.
- **Comprehensions & reductions:**
  - `[f(x) for x in xs where cond]` and `{k: v for k, v in d where cond}`.
  - Single-pass `summarize x in xs { n: count; active: count where x.ok; total: sum x.val; hi: max x.val default 0 }`. Access via `s.total` or `s["total"] ?? 0`.
  - History counts: `count adjacent a, b in xs where b > a` and `count earlier a, b in xs where a > b`.
- **Core builtins (all backends):** `len`, `sorted`, `keys`, `values`, `sum`, `min`, `max`, `abs`, `clamp(x, lo, hi)`, `round(x)` / `round(x, d)`, `floor`, `ceil`, `div_euclid`, `rem_euclid`, `text`/`to_text`, `to_fixed(x, d)`, `to_int`, `to_float`, `scalar`, `upper`/`lower`/`trim`, `contains`/`starts_with`/`ends_with`, `split(s, sep)`, `join(xs, sep)`, `replace(s, old, new)`, `range(n)`, `to_json`/`json_encode`, `from_json(s)` (needs target type annotation), `read_line()`.

## 2. Units & Exact Decimal Money
- Literals: `5 km`, `45 min`, `20 degC`, `19.99 USD`, `100 SEK`, `10.5 SEK per USD`.
- Extract plain number: `(distance / time) as km per h`, `total as SEK`. Convert `Money[SEK]`/`Money[USD]`/`Money[EUR]` ONLY via `Rate[TO, FROM]` (`10 USD * (10.5 SEK per USD)`).
- `Money[...]` arithmetic (`+`, `-`, `*`) uses **exact decimal arithmetic** at runtime (`0.1 SEK + 0.2 SEK == 0.3 SEK`, `19.99 USD * 3 == 59.97 USD`).
- Declared custom tags: `unit px` / `currency EUR`, tag via `10 as EUR`, extract via `scalar(x)`.

## 3. Modules & Cross-Ecosystem Libraries
- Local B modules: `import "./model.bee" as m` (call `m.fn(...)`, `m.Enum.Variant`, `m.Record(...)`).
- Foreign libraries: `use py:math as m`, `use js:"semver" as semver` (auto-discovers `.d.ts` for npm packages), `use go:"./pkg" as g`, `use rust:"./crate" as r`, `use cs:"./proj" as c`, `use net:System.Math as Math`. Add `foreign m.fn(Int) -> Float` only if no static signature exists.

## 4. Declarative Interactive Web UI (`b build --strict --target web`)
- **Typed colors & WCAG 2.1 AA styles:** `hex("#0f172a")`, `rgb(15, 23, 42)`. Layout units (`px`, `rem`, `pct`, `vh`, `vw`, `ms`, `deg`) cannot mix and dimensions must be non-negative.
  ```bee
  style Page { bg: hex("#f8fafc"), color: hex("#0f172a"), padding: 24 as px }
  style Card { bg: hex("#ffffff"), color: hex("#0f172a"), padding: 16 as px, radius: 12 as px }
  style PrimaryBtn { bg: hex("#1d4ed8"), color: hex("#ffffff"), padding_x: 14 as px, padding_y: 8 as px, radius: 8 as px }
  ```
  Ensure `color` vs `bg` contrast ≥ 4.5:1 (≥ 3.0:1 for headings). Allowed style props: `bg`, `color`, `border_color`, `border_width`, `padding`, `padding_x`, `padding_y`, `margin`, `gap`, `width`, `max_width`, `height`, `radius`, `font_size`, `columns`, `shadow`, `align`, `justify`, `wrap`, `transition`.
- **Reactive state & actions:**
  ```bee
  state { count: Int = 0, query: Text = "", dark: Bool = false }
  action inc() { count = count + 1 }
  action set_query(q: Text) { query = q }
  action set_dark(v: Bool) { dark = v }
  ```
  Derived `let` values recompute automatically on every action.
- **Views (`view app() = page(...)` required):**
  - Containers: `page(title: "...", style: ..., [...])`, `header([...])`, `main([...])`, `section([...])`, `col([...])`, `row([...])`, `grid([...])`, `card([...])`, `box([...])`, `divider()`, `empty()`.
  - Display: `heading(1, "Title")`, `text("Body")`, `badge("Tag", style: ...)`, `metric("Label", value_text, style: ...)`.
  - Interactive (non-empty `label` required; `label` may be positional 1st arg or `label:`):
    - `button("Save", on_click: inc, style: PrimaryBtn)` (or `on_click: set_id(x)`).
    - `input("Search", value: query, on_input: set_query)` (`Action[Text]`).
    - `number_input("Budget", value: budget, on_input: set_budget, min: 0, max: 1000, step: 10)`.
    - `select("Region", value: reg, options: ["All", "SE"], on_change: set_reg)`.
    - `toggle("Dark mode", checked: dark, on_toggle: set_dark)` (`Action` or `Action[Bool]`).
  - Visuals/SVG:
    - `progress_bar("Usage", value: used, max: cap, color: hex("#059669"))`.
    - `bar_chart("Spend", items: [record { label: "A", value: 10.0, color: hex("#2563eb") }], width: 480 as px)`.
    - `svg(label: "Chart", width: 200 as px, height: 80 as px, [svg_rect(...), svg_line(...), svg_circle(...), svg_text(...)])`.
