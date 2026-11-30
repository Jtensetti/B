# Study C Results: Visual & Interactive False Friends (B 0.21 vs TypeScript + HTML + CSS)

Measured purely via real static checkers before execution (`b check --strict` vs `tsc --strict --noEmit --noImplicitReturns --noFallthroughCasesInSwitch`).

## Headline Summary

| Stack | Planted Faults Stopped | Recall | Clean Controls Rejected (FP) |
|---|---:|---:|---:|
| **B 0.21 (`b check --strict`)** | **30 / 30** | **100.0%** | **0 / 6 (0.0%)** |
| **TypeScript (`tsc --strict`) + HTML + CSS** | 4 / 30 | 13.3% | 0 / 6 (0.0%) |

## Breakdown by Category

| Category | B 0.21 Stopped | TypeScript + HTML + CSS Stopped | B FP | TS FP |
|---|---:|---:|---:|---:|
| `accessibility_fault` | **5 / 5** | 0 / 5 | 0 | 0 |
| `broken_event_binding` | **5 / 5** | 2 / 5 | 0 | 0 |
| `invalid_layout_bounds` | **5 / 5** | 0 / 5 | 0 | 0 |
| `low_contrast` | **5 / 5** | 0 / 5 | 0 | 0 |
| `mixed_layout_units` | **5 / 5** | 0 / 5 | 0 | 0 |
| `non_exhaustive_ui_enum` | **5 / 5** | 2 / 5 | 0 | 0 |

## Reproduce

```bash
python3 experiments/web-false-friends/run_study.py
```

Full per-case diagnostics are saved in [`results.json`](results.json).
