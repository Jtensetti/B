# Immortal Backward Compatibility Suite (B Tools 0.37.0)

Proves offline eternal execution across all **35 frozen B editions (`0.1`–`0.33`)** and **10 breaking upstream library mutations** with zero edits to legacy client source.

## Headline Summary

| Check | Result |
|---|---:|
| Historical source editions sealed & executed offline (`bvm`) | **35 / 35** (100.0%) |
| Sealed capsules surviving deleted v1 library | **10 / 10** (100.0%) |
| Breaking v2 upgrades rejected with zero downtime (working binary preserved) | **10 / 10** (100.0%) |
| Zero-client-edit (`0` bytes changed) upgrades via checked B adapters | **10 / 10** (100.0%) |

## Scenarios

| ID | Client Edition | Breaking Library Change | Blocked & Preserved | Adapter Upgrade (0 Client Edits) |
|---|---|---|---|---|
| `M01_fn_rename` | `0.1` | Function rename (tariff -> compute_tariff) on frozen B 0.1 client | PASS | PASS |
| `M02_currency_scale` | `0.20.1` | Monetary unit scaling (EUR -> cents, x100) on frozen B 0.20.1 client | PASS | PASS |
| `M03_unit_km_to_m` | `0.25` | Physical unit drift (km -> meters, x1000) on frozen B 0.25 client | PASS | PASS |
| `M04_vat_policy_drift` | `0.33` | Silent VAT-exclusive -> VAT-inclusive (x1.25) policy change | PASS | PASS |
| `M05_added_parameter` | `0.20.1` | Added required parameter (rate(w) -> rate(w, zone)) on B 0.20.1 client | PASS | PASS |
| `M06_swapped_args` | `0.33` | Swapped argument order (discount(price, pct) -> discount(pct, price)) | PASS | PASS |
| `M07_record_field_rename` | `0.33` | Return record field renamed (total -> amount_due) | PASS | PASS |
| `M08_rounding_mode_change` | `0.33` | Rounding rule changed silently (floor -> ceil) in upstream tax calc | PASS | PASS |
| `M09_option_return_change` | `0.33` | Return type changed from Int to Option[Int] (none on 0 -> legacy 0) | PASS | PASS |
| `M10_cross_edition_enum_rewrite` | `0.1` | Frozen B 0.1 client upgraded to B 0.37 v2 library using enum/match | PASS | PASS |

## Reproduce

```bash
python3 experiments/immortal-compat/run_benchmark.py
```
