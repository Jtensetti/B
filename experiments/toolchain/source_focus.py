"""Verify source slices against pinned Comb, independent line boundaries and reverse edges."""

import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile


COST = runpy.run_path(str(Path(__file__).with_name("index_cost.py")))
REPO, COVERAGE = COST["REPO"], COST["COVERAGE"]
require, decode, canonical = COST["require"], COST["decode"], COST["canonical"]
digest, size = COST["digest"], COST["size"]
UNSUPPORTED = {
    "Jtensetti/B/examples/" + name: line
    for name, line in {
        "for-models/change.bee": 6,
        "handoffs/dispatch.bee": 2,
        "learn/biljett.bee": 1,
        "learn/shop.bee": 3,
        "learn/tickets.bee": 3,
    }.items()
}
NO_ROOT = {
    f"Jtensetti/B/experiments/first-try-100/submissions/b/B{i}/solution.bee"
    for i in ("05", "12", "18", "19", "24")
}
LIVE = "bootstrap/compiler.bee"
QUERIES = ("expression", "compile", "lexChars")


def blocks(raw, statements):
    """These fixtures put top-level keywords at column one. Check each against Comb."""
    lines = raw.splitlines(keepends=True)
    starts = []
    for i, line in enumerate(lines):
        match = re.match(r"^([a-z]+)\b(?:[ \t]+(\w+))?", line.decode("utf-8-sig" if not i else "utf-8"))
        if match:
            starts.append((i, *match.groups()))
    require(len(starts) == len(statements), "cannot independently locate every statement")
    mapped = {"domain": "permit", "group": "permit", "example": "example_check"}
    result = []
    for i, (start, op, name) in enumerate(starts):
        stmt = statements[i]
        require(
            mapped.get(op, op) == stmt["op"] and (not stmt["name"] or name == stmt["name"]),
            f"line {start + 1} disagrees with statement {i}",
        )
        end = starts[i + 1][0] if i + 1 < len(starts) else len(lines)
        while end > start and not lines[end - 1].strip():
            end -= 1
        result.append([start + 1, end, b"".join(lines[start:end]).decode("utf-8")])
    return result


def expected(raw, index, changed):
    pieces = blocks(raw, index["statements"])
    graph = COST["IMPACT"]["graph_oracle"](index, changed)
    return dict(
        schema="bir.focus/1",
        source_sha256=digest(raw),
        changed=graph["changed"],
        statements=[[*entry, *pieces[entry[0]]] for entry in graph["affected"]],
    )


def boundaries():
    # The BOM belongs to the first selected slice. Preserve internal blank lines,
    # exclude inter-statement padding and retain only the last physical line ending.
    for eol, label in (("\n", "lf"), ("\r\n", "crlf")):
        for bom, ending in (("", ""), ("\ufeff", eol), ("\ufeff", eol * 3)):
            text = eol.join(
                ("fn nästa(n: Int) -> Int =", "    let x = n + 1", "", "    x", "", "print nästa(3)")
            )
            yield f"{label}-bom{int(bool(bom))}-end{ending.count(eol)}", (bom + text + ending).encode()


def summarize(rows, tokens):
    accepted = [r for r in rows if r["status"] == "verified"]
    result = dict(cases=len(rows))
    for status in ("verified", "unsupported", "no_root", "failed"):
        result[status] = sum(r["status"] == status for r in rows)
    result["selected"] = sum(r["selected"] for r in accepted)
    result["roots"] = sum(r["roots"] for r in accepted)
    for unit in ("bytes", "tokens") if tokens else ("bytes",):
        result[unit] = {view: sum(r[view][unit] for r in accepted) for view in ("source", "response")}
        deltas = [r["response"][unit] - r["source"][unit] for r in accepted]
        result[unit].update(
            smaller=sum(d < 0 for d in deltas), equal=deltas.count(0), larger=sum(d > 0 for d in deltas)
        )
    return result


def measure(bee, queens, tokens):
    tokenizer = spec = None
    if tokens:
        import tiktoken
        from importlib.metadata import version

        tokenizer = tiktoken.get_encoding("o200k_base")
        spec = dict(
            package="tiktoken", version=version("tiktoken"), encoding=tokenizer.name, method="encode_ordinary"
        )

    plan, pins, checkpoint = COST["inventory"]()
    require((NO_ROOT | UNSUPPORTED.keys()) <= pins.keys(), "missing negative controls")
    bee_hash = digest(bee.read_bytes())
    live = (REPO / LIVE).read_bytes()
    report = dict(
        corpus_sha256=COVERAGE["PLAN_SHA256"],
        checkpoint_sha256=checkpoint,
        bee_sha256=bee_hash,
        edition=plan["edition"],
        tokenizer=spec,
        frozen_population=dict(paths=432, accepted=len(pins), both_rejected=432 - len(pins)),
        scope="One combined query per frozen path, each with all fn and let names. "
        "A missing name probes paths without roots. Five paths lack span support.",
        comparison="Totals include verified queries only, counting full JSON stdout and the "
        "whole input per query. Selected consumers need not form a complete program.",
    )
    with tempfile.TemporaryDirectory(prefix="bee-source-focus-") as work:
        temp = Path(work)
        require(not any((p / "b.toml").exists() for p in temp.parents), "choose a clean temporary directory")
        frozen = []
        for i, repo in enumerate((REPO, queens)):
            origin, root = plan["sources"][i], temp / str(i)
            COVERAGE["extract"](repo, origin, root)
            for name in origin["files"]:
                key = origin["repository"] + "/" + name
                if key in pins:
                    frozen.append((key, root / name))
        require({k for k, _ in frozen} == set(pins) and len(frozen) == len(pins), "missing inputs")

        def invoke(*args):
            return subprocess.run(
                [bee, *args],
                input=b"",
                capture_output=True,
                timeout=60,
                cwd=temp,
                env={"PATH": "", "HOME": work},
            )

        def one(key, raw, original=None, single=None):
            row = dict(path=key, source=size(raw, tokenizer), status="failed")
            if single:
                row["query"] = single
            stage = "build"
            try:
                # The build sees the frozen tree with an explicit edition. Focus
                # has no edition flag, so give it identical bytes outside manifests.
                source, product = temp / "input.bee", temp / "input.comb"
                source.write_bytes(raw)
                product.unlink(missing_ok=True)
                build = invoke(
                    "build",
                    original or source,
                    "--edition",
                    plan["edition"],
                    "--target",
                    "comb",
                    "-o",
                    product,
                )
                require(
                    not build.returncode and not build.stdout and not build.stderr and product.is_file(),
                    f"build failed {build.returncode} {build.stderr[:160]!r}",
                )
                comb = product.read_bytes()
                product.unlink()
                row["comb_sha256"] = digest(comb)
                require(key not in pins or pins[key] == row["comb_sha256"], "pinned Comb changed")
                stage = "graph"
                index = COST["VERIFY"]["oracle"](decode(comb))
                roots = [s["name"] for s in index["statements"] if s["op"] in ("fn", "let")]
                require((not roots) == (key in NO_ROOT), "unexpected root population")
                names = [single] if single else roots
                row.update(roots=len(names), statements=len(index["statements"]))
                stage = "focus"
                proc = invoke("bir", "focus", source, *(names or ["missingRoot"]))
                require(source.read_bytes() == raw, "source modified")
                if key in UNSUPPORTED or not names:
                    code = "E_SPANS" if names else "E_CONTRACT"
                    detail = proc.stderr.rstrip()
                    correct = (
                        detail.endswith(f":{UNSUPPORTED[key]}".encode()) if names else b"validRoots" in detail
                    )
                    require(
                        proc.returncode == 1
                        and not proc.stdout
                        and detail.startswith(code.encode() + b":")
                        and correct
                        and b"panic" not in detail,
                        f"expected {code}, got {detail[:160]!r}",
                    )
                    row.update(status="unsupported" if names else "no_root", diagnostic=code)
                    if names:
                        row["line"] = UNSUPPORTED[key]
                    return row
                require(
                    not proc.returncode and not proc.stderr,
                    f"focus failed {proc.returncode} {proc.stderr[:160]!r}",
                )
                data = proc.stdout
                require(data.endswith(b"\n") and data.count(b"\n") == 1, "expected one JSON line")
                stage = "compare"
                wanted = expected(raw, index, names)
                require(
                    canonical(decode(data)) == canonical(wanted), "wrong digest, selection, ranges or slices"
                )
                row.update(
                    status="verified", selected=len(wanted["statements"]), response=size(data, tokenizer)
                )
            except (
                AssertionError,
                KeyError,
                ValueError,
                TypeError,
                IndexError,
                OSError,
                subprocess.TimeoutExpired,
            ) as exc:
                message = (
                    str(exc).replace(work, "<work>").replace(str(REPO), "<repo>").replace(str(bee), "bee")
                )
                row["error"] = dict(stage=stage, reason=message[:300])
                print(key, single or "", stage, message[:300])
            return row

        def record(group, rows):
            report[group] = dict(summary=summarize(rows, tokens), rows=rows)

        record("frozen", [one(key, path.read_bytes(), path) for key, path in frozen])
        record("live", [one(LIVE, live, single=name) for name in QUERIES])
        record("boundaries", [one(key, raw) for key, raw in boundaries()])
    require(
        digest(bee.read_bytes()) == bee_hash and (REPO / LIVE).read_bytes() == live,
        "compiler changed during measurement",
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bee", required=True, type=Path)
    parser.add_argument("--queens", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--tokens", action="store_true", help="also count o200k_base tokens with tiktoken")
    args = parser.parse_args()
    require(not args.out.exists(), "use a new report path")
    report = measure(args.bee.resolve(strict=True), args.queens.resolve(strict=True), args.tokens)
    COVERAGE["write_json"](args.out, report)
    summary = {k: report[k]["summary"] for k in ("frozen", "live", "boundaries")}
    print(json.dumps(summary))
    return int(any(s["failed"] for s in summary.values()))


if __name__ == "__main__":
    raise SystemExit(main())
