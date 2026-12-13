# Measuring layout in Queen’s Hive

[Protocol](PLAN.md) · [Frozen workload and thresholds](measure.py) · [Independent output checks](verify.py)

The browser sends a document to a separate Bee process. These tests include
reading the model, computing styles, constructing tracks, emitting commands
and process startup. They exclude networking, HTML parsing, JavaScript and
drawing. The two feeds share a template. The browser caps the 1,000-story
feed at 19 CSS rules. None of the four inputs is a live site.

## Reproduce

Use the full history of B, Python 3.15 and Go 1.27.4 on an Apple Silicon Mac
where `/usr/bin/time -l /usr/bin/true` reports a positive resident set size.
Use a fresh output path. From the repository root run

```sh
git clone https://github.com/Jtensetti/queens-hive.git ../queens-hive
python3.15 experiments/browser-layout/measure.py ../queens-hive layout.json \
  --candidate "$(cat experiments/browser-layout/candidate.txt)"
```

The driver builds all three engines from Git archives. A new candidate
file on a development branch runs the same driver in Actions and retains
the report. The verification step compares 128 generated documents and 16
invalid inputs against both references, tests specific drawing properties,
then runs the browser tests. The candidate must match the engine tree at HEAD.

## Observations

The [first attempt](results/927a4ee.json) is invalid. The local execution
environment denied `sysctl kern.clockrate` to macOS time. Every wrapper
exited 1, and all 192 peak RSS fields are missing (represented by zero).
The matching output digests do not qualify this run. The same environment
prevented QuickJS from initializing its sandbox on both the base and candidate.
The eight page and command tests passed. The full browser suite requires a host
that permits the child process to set up its sandbox.
