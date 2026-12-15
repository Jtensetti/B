# Warehouse round trip on Linux

5,000 bins, 32 paired runs after one warmup. Includes process startup. All 132 outputs matched the expected content. Bee missed all three margins against Go.

[Protocol](https://github.com/Jtensetti/B/blob/ad56af460c6ca2227ded4a70e9e24eb0065b2ef6/experiments/browser-layout/warehouse/README.md) · [Raw samples](linux-628d879f.json) · [Next candidate](INLINE.md)

| Program | Median ms | p95 ms | Median peak KiB | Blocks with lower time for Bee |
| --- | ---: | ---: | ---: | ---: |
| Bee 628d879f | 21.65 | 76.74 | 15,096 | — |
| Go 1.25.14 | 23.07 | 39.68 | 9,548 | 20/32 |
| CPython 3.12.16 | 35.51 | 61.75 | 11,504 | 26/32 |
| Node 24.24.0 | 81.84 | 168.99 | 41,046 | 31/32 |

```sh
python3 experiments/browser-layout/warehouse/compare.py results.json
```
