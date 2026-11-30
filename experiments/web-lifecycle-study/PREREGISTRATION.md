# Study D Preregistration: Interactive Web Lifecycle (B 0.21 vs Strict TypeScript + HTML + CSS)

**Date:** 2026-11-27
**Goal conditions tested:** Conditions 1, 3, 4, and 5.

## 1. Frozen Artifact Digests (Recorded Prior to Solver Execution)

| File | SHA-256 | `o200k_base` tokens |
|---|---|---:|
| `tasks.py` | `7d93f3f809965019fb405b115267bde56c2320187cb7b682236803247b60ce49` | — |
| `harness.py` | `fb96908f0cd8f69b2c411b30b173901dc9212b3544ec259c360cfe7be261e5b5` | — |
| `B_WEB_GUIDE.md` | `3f1f362dcbb364c9a243fb01b8a22b523953f16967a3d2b612b1dfd5fa9b76cc` | **1,908** (cap ≤ 2,000) |
| `TS_WEB_GUIDE.md` | `55897fad44a99951131176a4ce7a694a1fdc7f4629a11f9b75ea931c677c866f` | 445 |

## 2. Experimental Matrix
- **3 interactive web applications:**
  1. `W1_currency_quote_studio` — Multi-Currency SaaS Quote Studio (typed USD/EUR, filters, annual/tier discounts, budget bar, dark mode, reset)
  2. `W2_incident_ops_board` — Live Incident Operations Board (enum status transitions, severity filter, SLA latency guardrails, escalation, resolution progress, night shift dark mode, bulk resolve, reset)
  3. `W3_sprint_capacity_planner` — Engineering Sprint Capacity Planner (track/assignee filters, search, velocity buffer effective capacity, load progress bar, dark mode, bulk complete, reset)
- **6 sequential stages per app:** Stage 0 (from empty source file(s)) + Stages 1–5 (5 consecutive feature changes, revealed one at a time via `./advance`).
- **2 stacks:**
  - **B 0.21:** starts with empty `solution.bee`; compiled with `b build solution.bee --strict --target web -o dist/index.html`.
  - **TypeScript + HTML + CSS:** starts with empty `index.html`, `styles.css`, `app.ts`; compiled with `tsc --strict --noImplicitReturns --noFallthroughCasesInSwitch --target ES2022 --lib ES2022,DOM` and bundled into `dist/index.html`.
- **3 independent solvers per stack (`s1`, `s2`, `s3`):** 3 tasks × 2 stacks × 3 solvers = **18 independent runs** (**108 graded stages** total).
- **Equal repair budget:** Max **3 `./submit` rounds per stage** (`MAX_ROUNDS = 3`). Solvers only see build errors + 2 public Playwright checks during `./submit`; hidden behavioral, SVG, accessibility, and computed-CSS WCAG 2.1 AA contrast checks execute only after `./advance` locks the stage.

## 3. Preregistered Pass Criteria
1. **Condition 1 (Composition from empty file + 5 edits):** All 9 B runs build cleanly from empty `solution.bee` via `b build --target web` across all 6 stages (0..5) on 3 tasks × 3 independent solvers.
2. **Condition 3 (Sharper error-rate test in real Chromium):** Under the equal 3-round budget, B's total remaining failed hidden+public checks across all 54 B stages is **≤** TypeScript + HTML + CSS's total remaining failed checks across all 54 TS+HTML+CSS stages.
3. **Condition 4 (Honest fullstack expressiveness):** B's total lifecycle output tokens (`o200k_base`, summed across all `./submit` rounds of Stages 0..5, AND final Stage 5 tokens) is **strictly lower** than TypeScript + HTML + CSS (`index.html + styles.css + app.ts` combined), with `B_WEB_GUIDE.md` ≤ 2,000 `o200k_base` tokens (actual: 1,908) and human-readable code.
4. **Condition 5 (Own language purity):** 0 raw inline HTML/CSS/JS violations in any B solution across all 9 runs.
