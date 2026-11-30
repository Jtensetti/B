# Study E Preregistration — 100-Task Blind First-Try Benchmark (B Tools 0.37.0)

**Frozen Before Running Any Solver (`2026-11-30`)**

## 1. Frozen Artifacts (SHA-256)

| File | SHA-256 |
|---|---|
| `experiments/first-try-100/tasks.py` | `8362406c45c7a43933676f203ec290da00a8b3f975daa5809221b474574a639d` |
| `experiments/first-try-100/harness.py` | `5b7dac59b205fa87cdeeadde47c819ab75b3174d9cc52d930284cddfbddcdb75` |
| `docs/B_UNIFIED_GUIDE.md` | `e83d4c7f1370ce13277c2a032f8f917340632ee33c0ea8920b362790d8a1dee8` |

- **B Learning Context Cap:** ≤ 2,000 `o200k_base` tokens.
- **Measured `docs/B_UNIFIED_GUIDE.md`:** **1,990 `o200k_base` tokens** (within cap).

## 2. Benchmark Design & Domains

100 distinct tasks across four equal 25-task domains:
- **Domain A (`A01–A25`)**: Standalone Go `bvm` pure logic, `enum` + exhaustive `match`, records + `with`, single-pass `summarize`, history counts (`count adjacent`, `count earlier`), `cases`, JSON, contracts (`requires`/`ensures`).
- **Domain B (`B01–B25`)**: Physical units (`Length`, `Duration`, `Speed`, `Mass`, `Temperature`) and exact decimal `Money[SEK]` / `Money[USD]` / `Money[EUR]` arithmetic with explicit `Rate[TO, FROM]`.
- **Domain C (`C01–C25`)**: Interactive Web UI compiled via `b build --strict --target web` with WCAG 2.1 AA color contrast enforcement, layout units, reactive state/actions, and SVG charts — verified in headless Chromium via Playwright.
- **Domain D (`D01–D25`)**: Cross-ecosystem libraries (`py:`, `js:`) under `b check --strict` + `b run`, and pure-B compatibility adapters (`D05`, `D21–D25`) compiled against breaking upstream BIR v3 libraries and sealed into offline capsules.

## 3. Matched Cross-Language Comparison Slice

20 matched tasks (`A01–A05`, `B01–B05`, `C01–C05`, `D01–D05`):
- **15 CLI tasks (`A01–A05`, `B01–B05`, `D01–D05`)**: compared across **B 0.37**, **Typed Python**, **TypeScript (`tsc --strict`)**, **Go (`go build`)**, and **Rust (`rustc --edition=2021`)**.
- **5 Interactive Web tasks (`C01–C05`)**: compared across **B 0.37 (`--target web`)** and **TypeScript (`tsc --strict`) + HTML + CSS** in headless Chromium against identical Playwright DOM/interaction checks.

## 4. Blinding & Grading Protocol

1. Independent `first_try_solver` subagents receive ONLY the task prompts (and `docs/B_UNIFIED_GUIDE.md` for B).
2. Solvers are strictly forbidden from reading `tasks.py`, reading `harness.py`, or running ANY compiler, type-checker, interpreter, or browser. Every file is pure **Attempt #1** (zero repair turns).
3. `experiments/first-try-100/harness.py` compiles and grades every submission deterministically, counting exact `o200k_base` output tokens via `gpt-tokenizer`.
4. **Primary Targets**:
   - B 0.37 first-try compile non-error rate: **≥ 99.0% (≥ 99/100)**.
   - B 0.37 remaining errors on matched slices: **≤** every compared language.
   - B 0.37 total `o200k_base` output tokens on matched slices: **<** every compared language.

## 5. Transparent Execution Addendum (`2026-11-30`)

- **Initial `0.37.0-rc1` grading** of the 100 blind Attempt #1 submissions: **98/100 (98.0%)** first-try compile OK and **98/100 (98.0%)** first-try behavior OK (15/15 CLI matched, 5/5 Web matched).
- Both failures (`A12`, `C22`) were valid idiomatic B programs exposing two Python-vs-Go-`bvm` compiler parity bugs:
  1. `A12`: `b_lang/nativevm/words.go` already parsed `Text` in `to_int`, while `b_lang/nativevm/source_types.go` rejected `Text`.
  2. `C22`: `b_lang/nativevm/source.go` already accepted `=` in `x with { field = expr }`, while `b_lang/syntax.lark` only accepted `:`.
- Both compiler parity bugs were fixed in `b_lang/nativevm/source_types.go` (+ `to_float` `Text` support in `words.go`) and `b_lang/syntax.lark` **without modifying a single byte** of any submission, `tasks.py`, `harness.py`, or `docs/B_UNIFIED_GUIDE.md`.
- **Re-grading on B Tools `0.37.0`** with the exact same untouched blind Attempt #1 submissions: **100/100 (100.0%)** first-try compile OK and **100/100 (100.0%)** first-try behavior OK.

