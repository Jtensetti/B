# Study C Preregistration: Visual & Interactive False Friends (B 0.21 vs TypeScript + HTML + CSS)

**Date:** 2026-11-27
**Language under test:** B 0.21 (`b check --strict`)
**Comparison stack:** Strict TypeScript (`tsc --strict --noEmit`, `noImplicitReturns: true`, `noFallthroughCasesInSwitch: true`, `lib: ["ES2022", "DOM"]`) + HTML + CSS.

## 1. Research Question & Hypothesis
Can B 0.21 statically catch visual, layout, accessibility, state, and exhaustive-UI "false friends" **before execution** (compile/check time only — never running the program or opening a browser), with **≥ 85% recall** and **0% false positives**, while idiomatic strict TypeScript + HTML + CSS stops substantially fewer?

## 2. Corpus Design (30 Planted Faults + 6 Clean Controls = 36 Cases)
Six categories × 5 realistic planted faults each, plus 1 clean control per category:

1. **`low_contrast` (5 faults + 1 control):**
   - `C01`: Low WCAG AA contrast on card (`#94a3b8` text on `#ffffff` background, 2.56:1 < 4.5:1).
   - `C02`: Low contrast on primary button (`#60a5fa` text on `#2563eb` background, 1.98:1 < 4.5:1).
   - `C03`: Low contrast on status badge (`#fde047` text on `#fefce8` background, 1.29:1 < 4.5:1).
   - `C04`: Low contrast introduced via style inheritance (`Child extends DarkCard` overrides `color: #334155` on `#0f172a` parent bg).
   - `C05`: Low contrast via inherited container background (dark text `#1e293b` placed inside a dark container `#0f172a`, or forgotten dark-mode branch).
2. **`mixed_layout_units` (5 faults + 1 control):**
   - `U01`: Adding `px` and `rem` (`(16 as px) + (2 as rem)`).
   - `U02`: Adding `px` and `pct` (`(200 as px) + (50 as pct)`).
   - `U03`: Bare unitless integer passed to `padding` (`padding: 16`).
   - `U04`: Duration unit `ms` passed to spatial property `width` (`width: 200 as ms`).
   - `U05`: Spatial unit `px` passed to `transition` duration (`transition: 150 as px`).
3. **`invalid_layout_bounds` (5 faults + 1 control):**
   - `L01`: Negative width (`width: -20 as px`).
   - `L02`: Negative padding (`padding: -8 as px`).
   - `L03`: Non-positive grid column count (`columns: 0`).
   - `L04`: Opacity outside `[0.0, 1.0]` (`opacity: 1.5`).
   - `L05`: Negative SVG circle radius (`svg_circle(..., r: -5, ...)`).
4. **`non_exhaustive_ui_enum` (5 faults + 1 control):**
   - `E01`: Missing enum variant in status badge label mapper.
   - `E02`: Missing enum variant in filter predicate.
   - `E03`: Missing enum variant in conditional view renderer.
   - `E04`: Missing payload variant in notification banner renderer.
   - `E05`: Missing enum variant in style selector.
5. **`broken_event_binding` (5 faults + 1 control):**
   - `B01`: Text `input` bound to an `Int`-expecting action.
   - `B02`: `button` `on_click` passed an unbound 1-argument action (missing bound argument).
   - `B03`: `number_input` bound to a `Text`-expecting action.
   - `B04`: Parameterized action called with wrong enum/argument type in `on_click`.
   - `B05`: Action mutating an undeclared state key.
6. **`accessibility_fault` (5 faults + 1 control):**
   - `A01`: Empty button accessible name (`button("", ...)`).
   - `A02`: Empty input accessible label (`input(label: "", ...)`).
   - `A03`: Invalid heading level (`heading(7, ...)`).
   - `A04`: Clickable `box` container without accessible `label`.
   - `A05`: Empty `aria-label` on `svg` / `bar_chart` graphic.

## 3. Measurement Protocol
- **B 0.21:** Run `b check --strict <case.bee>` (never executes program). Fault is stopped iff exit code != 0 with a compile/static error.
- **TypeScript + HTML + CSS:** Each case has an idiomatic `index.html`, `styles.css`, and `app.ts` representing the exact same UI code and planted fault. Run `tsc --strict --noEmit --noImplicitReturns --noFallthroughCasesInSwitch --target ES2022 --lib ES2022,DOM app.ts`. Fault is stopped iff `tsc` exits non-zero.
- **Pass criteria (Condition 2):**
  - B stops **≥ 85%** of the 30 planted faults (≥ 26/30).
  - B has **0/6 (0%) false positives** on clean controls.
  - TypeScript + HTML + CSS stops substantially fewer than B.
