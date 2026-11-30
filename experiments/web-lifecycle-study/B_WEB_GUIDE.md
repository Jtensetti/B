# B 0.21 Web Language Guide

B is a statically typed language compiling via BIR to standalone HTML + CSS + JS (`b build solution.bee --strict --target web -o dist/index.html`). Write pure B — never embed raw HTML, CSS, or JavaScript strings, and do **not** write `#` or `//` comments.

## 1. Core Syntax & Types
- Types: `Int`, `Float`, `Bool`, `Text`, `Color`, `Style`, `View`, `SvgNode`, `List[T]`, `Option[T]`.
- Bindings & functions: `let x = 10`, `let xs: List[Item] = [...]`, `fn f(x: Int) -> Text = ...`.
- Expressions: `if cond then a else b`, `let tmp = expr in body`.
- List comprehensions filter with `where` (never `if`):
  `[x for x in xs where x.active and str_contains(str_lower(x.name), str_lower(q))]`
- Units & currencies: `currency USD, EUR`, `unit ms`. Tag literals with `as`: `120.0 as USD`, `250 as ms`. Strip unit with `scalar(v)`. Convert currencies explicitly: `(scalar(v) * 0.92) as EUR`. Use shorthand `USD` or `Float[USD]` in type annotations.
- Nominal records & immutable updates:
  - `record Item { id: Int, name: Text, price: USD, qty: Int, active: Bool }`
  - Construct: `Item(id: 1, name: "Pro", price: 50.0 as USD, qty: 2, active: true)`
  - Update: `item with { qty: item.qty + 1 }`
  - Anonymous record (for `bar_chart`): `record { label: x.name, value: scalar(x.price), color: hex("#2563eb") }`
- Sum types (`enum`) & exhaustive `match` (compiler rejects any missing variant with `E_EXHAUSTIVE`):
  ```
  enum Tab { All, Open, Done }
  fn tab_label(t: Tab) -> Text = match t { Tab.All => "All", Tab.Open => "Open", Tab.Done => "Done" }
  ```
- Single-pass `summarize`:
  ```
  let stats = summarize x in visible { count: count; active: count where x.active; total: sum x.price * to_float(x.qty) }
  ```
- Builtins: `len`, `abs`, `min`, `max`, `to_text`, `to_int`, `to_float`, `to_fixed(x, d)`, `round_even`, `scalar`, `str_contains`, `str_lower`, `str_upper`, `str_trim`, `hex("#0f172a")`, `rgb(r, g, b)`, `contrast_ratio(fg, bg)`.

## 2. Styles & Static Visual Guarantees
Declare styles with `Color` (`hex`/`rgb`) and layout units (`px`, `rem`, `pct`, `vh`, `vw`, `ms`). The compiler statically enforces **WCAG 2.1 AA contrast** (≥ 4.5:1 normal, ≥ 3.0:1 large text) both inside each `style` and across inherited container backgrounds (including `if dark_mode then Dark else Light` pairs).
```
style PageLight { bg: hex("#f8fafc"), color: hex("#0f172a"), padding: 24 as px }
style PageDark  { bg: hex("#0f172a"), color: hex("#f8fafc"), padding: 24 as px }
style CardLight { bg: hex("#ffffff"), color: hex("#0f172a"), padding: 16 as px, radius: 12 as px, border_color: hex("#cbd5e1"), shadow: "sm" }
style CardDark  { bg: hex("#1e293b"), color: hex("#f8fafc"), padding: 16 as px, radius: 12 as px, border_color: hex("#334155"), shadow: "sm" }
style BtnActive { bg: hex("#1d4ed8"), color: hex("#ffffff"), padding_x: 14 as px, padding_y: 8 as px, radius: 8 as px }
style BtnIdle   { bg: hex("#e2e8f0"), color: hex("#0f172a"), padding_x: 14 as px, padding_y: 8 as px, radius: 8 as px }
```
Properties: `bg`, `color`, `border_color`, `accent`; `padding`, `padding_x`, `padding_y`, `margin`, `margin_top`, `margin_bottom`, `gap`, `radius`, `border_width`, `width`, `min_width`, `max_width`, `height`, `min_height`, `size` (typed lengths); `columns` (positive `Int`); `transition` (`ms`); `opacity` (`0.0..1.0`); `weight` (`"normal"|"medium"|"semibold"|"bold"`), `align`/`justify` (`"start"|"center"|"end"|"between"|"stretch"`), `wrap` (`"wrap"|"nowrap"`), `shadow` (`"none"|"sm"|"md"|"lg"`). Inheritance: `style Child extends Parent { ... }`.

## 3. Reactive State, Actions & Views
- `state { ... }` defines reactive variables (may reference earlier static `let`s).
- Top-level `let`s referencing `state` automatically recompute on every state update.
- `action name(params) { s1 = e1; s2 = e2 }` atomically updates state and re-renders.
- `view app() = page(title: "...", ...)` is the required entry point; helper views return `View`.

### UI & SVG Constructors
- Containers (children `List[View]` as last arg): `page(title, style?, [...])`, `header`, `main`, `section`, `box`, `row`, `col`, `grid`, `card` (`style?`, `id?`, `label?`, `on_click?`, `[...]`), `group([...])`, `empty()`, `divider(style?)`.
- Display: `heading(level: 1..6, text, style?)`, `text(content, style?)`, `badge(content, style?)`, `metric(label, value, style?)` (emits `[data-metric-label]`).
- Controls: `button(label, on_click: act | act(arg), style?, disabled?)`, `input(label, value, on_input: Action[Text], placeholder?, style?)`, `number_input(label, value, on_input: Action[Int|Float], min?, max?, step?, style?)`, `select(label, value, options: List[Text], on_change: Action[Text], style?)`, `toggle(label, checked, on_toggle: Action[Bool]|Action, style?)`.
- Charts & SVG: `progress_bar(label, value, max, color?, style?)`, `bar_chart(label, items: List[Record{label, value, color?}], width?: px, height?: px, color?, style?)`, `svg(label, width: px, height: px, [svg_rect/svg_circle/svg_line/svg_text])`.

## 4. Minimal Example
```
enum Filter { All, Active }
record Task { id: Int, name: Text, active: Bool }
let seed = [Task(id: 1, name: "API", active: true), Task(id: 2, name: "Docs", active: false)]
state { tasks: List[Task] = seed, filter: Filter = Filter.All }
action set_filter(f: Filter) { filter = f }
action toggle_task(tid: Int) { tasks = [if t.id == tid then t with { active: not t.active } else t for t in tasks] }
let visible = [t for t in tasks where match filter { Filter.All => true, Filter.Active => t.active }]
style Page { bg: hex("#f8fafc"), color: hex("#0f172a"), padding: 24 as px }
style Btn  { bg: hex("#1d4ed8"), color: hex("#ffffff"), padding_x: 12 as px, padding_y: 8 as px, radius: 8 as px }
view app() = page(title: "Demo", style: Page, [
    heading(1, "Demo"),
    row([button("All", on_click: set_filter(Filter.All), style: Btn), button("Active", on_click: set_filter(Filter.Active), style: Btn)]),
    metric("Visible", to_text(len(visible))),
    bar_chart(label: "Tasks", items: [record { label: t.name, value: if t.active then 1 else 0 } for t in visible])
])
```
