"""Score the one observed matrix, retaining missing observations and individual overruns."""

import csv
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CASES, HERE, PAIRS, PLATFORMS, provenance, require, write

BUDGETS = {"cold": {"startup_ms": (0.10, 100.0)}, "warm": {"startup_ms": (0.05, 10.0)}}
OTHER = {"steady_ms": (0.01, 0.0), "peak_rss_kib": (0.05, 10240.0)}


def numeric(v):
    return type(v) in (float, int) and math.isfinite(v) and v > 0


def score(root, out):
    expected = provenance()
    answers = json.loads((HERE / "answers.json").read_bytes())
    require(set(answers) == set(CASES), "unexpected answer set")
    out.mkdir(parents=True, exist_ok=True)
    master = root / "deliveries.json"
    book = json.loads(master.read_bytes()) if master.is_file() else {}
    require(
        not book or all(book.get(k) == v for k, v in expected.items()),
        "foreign assembly",
    )
    scores = dict(expected, rows=[], condition2=False, condition3=False)
    problems = []
    for p in PLATFORMS:
        receipt = root / (p + ".json")
        raw = json.loads(receipt.read_bytes()) if receipt.is_file() else {}
        require(
            not raw
            or (
                raw.get("platform") == p
                and all(raw.get(k) == v for k, v in expected.items())
            ),
            "foreign platform evidence " + p,
        )
        controls = (
            raw.get("blocked", {}).get("code") == 41
            and raw.get("unrestricted", {}).get("code") == 0
            and not raw.get("error")
        )
        for name in CASES:
            entry = raw.get("cases", {}).get(name, {})
            delivery = book.get("cases", {}).get(name, {})
            same = bool(
                entry.get("sha256") and entry["sha256"] == delivery.get("sha256")
            )
            answer = answers[name]

            def correct(obs):
                return (
                    obs.get("complete") is True
                    and obs.get("output") == answer
                    and obs.get("ready") == name + "-ready"
                )

            concurrent = True
            for phase, count in (
                ("all_cold", 1),
                ("all_warm", 1),
                ("same_cold", 4 if name == "numpy" else 0),
            ):
                subset = [
                    s
                    for s in raw.get("bursts", {}).get(phase, [])
                    if s.get("case") == name
                ]
                concurrent &= len(subset) == count and all(correct(s) for s in subset)
            observations = entry.get("runs", [])
            errors = []
            if not controls:
                errors.append("offline or recipient control unavailable")
            if not same:
                errors.append("unverified package bytes")
            if not correct(entry.get("offline", {})):
                errors.append("offline result")
            if not correct(entry.get("warmup", {})):
                errors.append("warmup result")
            if not concurrent:
                errors.append("concurrent result")
            if entry.get("error"):
                errors.append(entry["error"])
            eligible = (
                controls
                and same
                and bool(entry.get("native", {}).get("selector"))
                and bool(entry.get("native", {}).get("entry_arch"))
                and not entry.get("error")
            )
            first_problem = len(problems)

            def problem(mode, pair, metric, base, packed, limit, status):
                problems.append(
                    [p, name, mode, pair, metric, base, packed, limit, status]
                )

            space = delivery.get("space", {}).get("format_fraction")
            if type(space) not in (int, float) or not math.isfinite(space) or space < 0:
                problem("archive", "", "format_fraction", "", "", 0.05, "missing")
            elif space > 0.05:
                problem("archive", "", "format_fraction", "", space, 0.05, "over")
            correct_pairs = 0
            for mode in ("cold", "warm"):
                for i in range(1, PAIRS + 1):
                    matches = [
                        o for o in observations if (o["mode"], o["pair"]) == (mode, i)
                    ]
                    pair = matches[0] if len(matches) == 1 else {}
                    direct, pack = pair.get("direct", {}), pair.get("pack", {})
                    valid = correct(pack) and correct(direct)
                    correct_pairs += int(valid)
                    for metric, (fraction, absolute) in (BUDGETS[mode] | OTHER).items():
                        d, v = direct.get(metric), pack.get(metric)
                        if (
                            not eligible
                            or not valid
                            or not numeric(d)
                            or not numeric(v)
                        ):
                            problem(mode, i, metric, d, v, "", "missing_or_invalid")
                        elif v > d + max(absolute, fraction * d):
                            problem(
                                mode,
                                i,
                                metric,
                                d,
                                v,
                                d + max(absolute, fraction * d),
                                "over",
                            )
            if correct_pairs != 2 * PAIRS or len(observations) != 2 * PAIRS:
                errors.append(
                    f"{correct_pairs}/{2 * PAIRS} complete correct observation pairs"
                )
            cost_problems = problems[first_problem:]
            scores["rows"].append(
                dict(
                    platform=p,
                    case=name,
                    correct_pairs=correct_pairs,
                    condition2=not errors,
                    condition3=(not errors and eligible and not cost_problems),
                    errors=errors,
                    overruns=sum(x[-1] == "over" for x in cost_problems),
                    missing=sum(x[-1] != "over" for x in cost_problems),
                )
            )
    scores["condition2"] = all(r["condition2"] for r in scores["rows"])
    scores["condition3"] = all(r["condition3"] for r in scores["rows"])
    scores["overruns"] = sum(r["overruns"] for r in scores["rows"])
    scores["missing"] = sum(r["missing"] for r in scores["rows"])
    write(out / "scores.json", scores)
    with (out / "overruns.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "platform",
                "package",
                "cache",
                "pair",
                "metric",
                "direct",
                "packaged",
                "ceiling",
                "status",
            ]
        )
        writer.writerows(problems)
    print(
        "C2",
        scores["condition2"],
        "C3",
        scores["condition3"],
        "overruns",
        scores["overruns"],
        "missing",
        scores["missing"],
    )


if __name__ == "__main__":
    score(*(Path(x).resolve() for x in sys.argv[1:]))
