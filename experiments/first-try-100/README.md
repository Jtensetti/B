# Study E Results: 100-Task Blind First-Try Benchmark (B Tools 0.37.0)

Strict **1-shot blind first-try** evaluation (solvers write Attempt #1 without running any compiler or viewing hidden tests).

## Headline: B 0.37 Across All 100 Tasks

| Domain | Tasks | First-Try Compile OK | First-Try Behavior OK | Remaining Errors | Total `o200k_base` Tokens | Mean Tokens |
|---|---:|---:|---:|---:|---:|---:|
| A: Standalone `bvm` Logic / Enums / Records / Contracts | 25 | **25/25 (100.0%)** | **25/25 (100.0%)** | 0 | 1,737 | 69.5 |
| B: Physical Units & Exact Decimal Money (`bvm`) | 25 | **25/25 (100.0%)** | **25/25 (100.0%)** | 0 | 1,075 | 43.0 |
| C: Interactive Web UI / WCAG AA / SVG (Chromium) | 25 | **25/25 (100.0%)** | **25/25 (100.0%)** | 0 | 5,574 | 223.0 |
| D: Cross-Ecosystem Libraries & Compatibility Adapters | 25 | **25/25 (100.0%)** | **25/25 (100.0%)** | 0 | 702 | 28.1 |
| **TOTAL (All 100 Tasks)** | **100** | **100/100 (100.0%)** | **100/100 (100.0%)** | **0** | **9,088** | **90.9** |

## Matched Cross-Language Comparison (15 CLI Tasks: A01–A05, B01–B05, D01–D05)

| Language | First-Try Compile OK | First-Try Behavior OK | Remaining Errors | Total `o200k_base` Tokens | Ratio vs B |
|---|---:|---:|---:|---:|---:|
| **B 0.37** | 15/15 (100.0%) | 15/15 (100.0%) | 0 | 918 | 1.00× |
| Typed Python | 15/15 (100.0%) | 15/15 (100.0%) | 0 | 2,069 | 2.25× |
| TypeScript (`tsc --strict`) | 15/15 (100.0%) | 14/15 (93.3%) | 1 | 2,861 | 3.12× |
| Go (`go build`) | 15/15 (100.0%) | 14/15 (93.3%) | 1 | 2,072 | 2.26× |
| Rust (`rustc`) | 15/15 (100.0%) | 14/15 (93.3%) | 1 | 2,920 | 3.18× |

## Matched Interactive Web Comparison (5 Chromium Tasks: C01–C05)

| Stack | First-Try Compile OK | First-Try Behavior OK | Remaining Errors | Total `o200k_base` Tokens | Ratio vs B |
|---|---:|---:|---:|---:|---:|
| **B 0.37 (`--target web`)** | 5/5 (100.0%) | 5/5 (100.0%) | 0 | 1,122 | 1.00× |
| TypeScript (`tsc --strict`) + HTML + CSS | 5/5 (100.0%) | 5/5 (100.0%) | 0 | 6,546 | 5.83× |
