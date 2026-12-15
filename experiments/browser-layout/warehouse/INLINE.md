# Small typed dictionaries

The first four keys use inline storage. The fifth promotes the dictionary to an ordered map.

[Plan](https://github.com/Jtensetti/B/blob/fd393f6cef295e9f6bc9043a78d2cb8f8fce45d1/experiments/browser-layout/warehouse/INLINE.md) · [Paired results](linux-c8e67d3c.json) · [Cross-language plan](https://github.com/Jtensetti/B/blob/de54edf790087c156b66579fa47c5e2cf6cea0ab/experiments/browser-layout/warehouse/INLINE.md) · [Reference results](references-c8e67d3c.json)

## 628d879f and c8e67d3c

| Control | Median ms, pin → candidate | p95 ms | Median peak KiB | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| Warehouse | 26.00 → 19.68 | 49.58 → 46.48 | 15,096 → 11,256 | 24/32 |
| QH 150 image cards | 34.24 → 30.48 | 47.44 → 39.91 | 9,592 → 9,720 | 23/32 |

Allocations fell from 95,514 to 50,754 per warehouse iteration. QH peak memory rose 1.33%. The host was shared with a fuzz job for part of this series.

## Separate warehouse comparison

| Program | Median ms | p95 ms | Median peak KiB | Pairs with faster Bee |
| --- | ---: | ---: | ---: | ---: |
| Bee c8e67d3c | 14.53 | 24.19 | 11,128 | — |
| Go 1.25.14 | 22.80 | 30.77 | 9,548 | 31/32 |
| CPython 3.12.16 | 35.28 | 49.92 | 11,504 | 32/32 |
| Node 24.24.0 | 85.02 | 136.92 | 41,132 | 32/32 |

All outputs matched. Bee missed the 10% memory target against Go and CPython. These results cover one input on one Linux host.

```sh
python3 experiments/browser-layout/warehouse/inline.py ../queens-hive paired.json
python3 experiments/browser-layout/warehouse/compare.py --inline external.json
```
