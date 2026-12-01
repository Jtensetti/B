# First blind dependency-upgrade pilot

The checker at `9ae524f` correctly attributed four of six contract breaks and accepted five of six correct changes. All four credited detections were isolated calls to the candidate library before client startup. One additional faulty signature was rejected with a generic diagnostic. Under the registered scoring rule this earns no detection. The changed parking-price cap passed every example the consumer had supplied.

Separate agents prepared the twelve synthetic Python providers and implemented and ran the evaluator. The author fixed the client examples before preparing the candidates. This was an internal, purposive pilot with the oracle withheld until the predictions were published. It gives no estimate of the fraction of faults caught in real packages.

| Published evidence | Detected faults | Correct updates accepted |
|---|---:|---:|
| [Blind predictions](observations.json) and [original score](score.json) | 4/6 | 5/6 |
| [Development replay after disclosure](post-disclosure.json), same twelve cases and unchanged inputs | 5/6 | 6/6 |

The settlement control adds a trailing optional argument while preserving old calls. The update to the checker recognizes this compatible extension and still checks stored outputs. The meters fault adds a required argument. The new diagnostic identifies the operation and its incompatible signature. The development replay contains one attributed static rejection and four isolated rejections.

The parking provider raised the maximum charge from 180 to 195 cents. The old consumer supplied examples only up to 95 minutes. Owners can now give `b qualify --cases` an inclusive integer domain such as `{"py:parking.charge":{"int_range":[0,180]}}`. In a separate demonstration after disclosure the ordinary v1 lock recorded all 181 old outputs and rejected the upgrade at 141 minutes, reporting expected 180 and observed 195. The original cases and both denominators in the table are unchanged.

## Reproduce the blind score

The [sampling plan](SAMPLING.md), [registration](registration.json), [method](../PROTOCOL.md), [unsealed oracle](oracle.json) and [witnesses](witnesses.json) are included. The [registration commit](https://github.com/Jtensetti/B/commit/fe1b419f781a28bf48bc498d60a555fe752c4f40) predates the [prediction commit](https://github.com/Jtensetti/B/commit/1206ea8a7b2e16139c37ca2cada53e49e5c2fc08).

Run from the experiment directory containing `evaluate.py`. Use a fresh output path.

```sh
python evaluate.py score pilot/registration.json pilot/observations.json pilot/oracle.json \
  --observations-sha256 4943f97a761460546c30a1d5a4eb9b71dec37571d2fb74826d9a55906439cb35 --out /tmp/pilot-score.json
cmp pilot/score.json /tmp/pilot-score.json
```

To reproduce the original calls, check out revision `9ae524f26f168d80b62cfbd7f30f7f40062d291e` in a separate clean tree. With the project dependencies installed, run `python evaluate.py measure pilot/registration.json pilot/cases --engine-root /path/to/clean/tree --out /tmp/observations.json`. Environment metadata can differ. The scoring example above uses the exact archived prediction file.
