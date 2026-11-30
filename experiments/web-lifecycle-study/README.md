# Study D Results: Interactive Web Lifecycle (B 0.21 vs Strict TypeScript + HTML + CSS)

Completed runs: **18** (3 interactive web apps × 6 stages × 3 independent solvers per stack = 54 B stages + 54 TS+HTML+CSS stages, graded in real headless Chromium via Playwright).

## Headline Summary

| Metric | B 0.21 (`b build --strict --target web`) | TypeScript (`tsc --strict`) + HTML + CSS |
|---|---:|---:|
| Completed runs / stages | 9 runs / 54 stages | 9 runs / 54 stages |
| Clean builds across stages | 54 / 54 | 54 / 54 |
| Total `./submit` rounds used (max 162) | 70 | 62 |
| Public + Hidden Chromium checks passed | **255 / 255** (100.0%) | 254 / 255 (99.6%) |
| **Remaining errors (failed checks)** | **0** | **1** |
| **Total lifecycle output tokens (`o200k_base`)** | **205,319** (46.8% of TS) | 438,451 |
| Mean lifecycle tokens / run | 22,813.2 | 48,716.8 |
| Mean final Stage 5 tokens / app | **4,236.6** (49.8% of TS) | 8,506.2 |
| Learning guide (`o200k_base` tokens, cap ≤ 2,000) | **1,908** | 445 |
| Raw inline HTML/CSS/JS violations (Condition 5) | **0** | N/A |

## Breakdown by Application

| App | B Remaining Errors | TS Remaining Errors | B Mean Lifecycle Tokens | TS Mean Lifecycle Tokens | B Mean Final Tokens | TS Mean Final Tokens |
|---|---:|---:|---:|---:|---:|---:|
| `W1_currency_quote_studio` | **0** (96/96) | 0 (96/96) | **20,186.0** | 49,136.7 | **4,177.3** | 8,448.0 |
| `W2_incident_ops_board` | **0** (81/81) | 1 (80/81) | **25,846.7** | 50,800.3 | **4,420.3** | 8,731.3 |
| `W3_sprint_capacity_planner` | **0** (78/78) | 0 (78/78) | **22,407.0** | 46,213.3 | **4,112.0** | 8,339.3 |

## Remaining Failures Detail

### B 0.21 (0 failure(s))
- None.

### TypeScript + HTML + CSS (1 failure(s))
- `W2_incident_ops_board__ts__s1` Stage 2 (hidden/sla_with_filter): Metric 'SLA Breaches': expected '0', got '4'

