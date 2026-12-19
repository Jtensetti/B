"""Measure the frozen QH article decoder without running layout or painting."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from measure import digest, fixtures
import noise


ARTICLE_SHA256 = "07477681faf3dd702ff42bab2771d387bc7974fc5c08ea9831902877e795f6bd"
ARTICLE_NODES = 2026
ARTICLE_ATOMS = 5051
SUMMARY = b"[2026,5051,0,0]\n"
SUMMARY_LINE = "print write_json([tally(doc.nodes), tally(doc.atoms), tally(doc.css), tally(doc.palette)])"
BENCHMARK = re.compile(
    r"^BenchmarkRuntimeProgram-\d+\s+\d+\s+([0-9.]+)\s+ns/op.*?\s+(\d+)\s+B/op\s+(\d+)\s+allocs/op\s*$",
    re.MULTILINE,
)
PROFILE_TOTAL = re.compile(r"^Total:\s+(\d+)$", re.MULTILINE)
PROFILE_LINE = re.compile(r"^\s*(\.|\d+)\s+(\.|\d+)\s+\d+:\s*(.*?)\s*$", re.MULTILINE)


def percentile(values, proportion=.95):
    ordered = sorted(values)
    return ordered[math.ceil(proportion * len(ordered)) - 1]


def summarize_rows(rows, keys):
    return {key: {"median": statistics.median(row[key] for row in rows),
                  "p95": percentile([row[key] for row in rows])}
            for key in keys}


def fixed_article(browser):
    articles = [model for name, model in fixtures(browser) if name == "article"]
    if len(articles) != 1:
        raise ValueError("frozen browser fixtures must contain exactly one article")
    model = articles[0]
    raw = json.dumps(model).encode()
    if (digest(raw) != ARTICLE_SHA256 or len(model.get("nodes", [])) != ARTICLE_NODES
            or len(model.get("atoms", [])) != ARTICLE_ATOMS or model.get("css") != ""
            or model.get("palette") != {}):
        raise ValueError("article workload differs from the frozen browser-layout fixture")
    return model, raw


def parse_benchmarks(log):
    rows = [{"ns_per_op": float(ns), "bytes_per_op": int(size),
             "allocations_per_op": int(objects)}
            for ns, size, objects in BENCHMARK.findall(log)]
    if not rows:
        raise ValueError("BenchmarkRuntimeProgram did not report benchmark memory metrics")
    return rows


def parse_allocation_profile(log):
    total = PROFILE_TOTAL.search(log)
    if not total:
        raise ValueError("allocation profile did not report a total")
    lines = [(0 if flat == "." else int(flat), 0 if cumulative == "." else int(cumulative),
              source)
             for flat, cumulative, source in PROFILE_LINE.findall(log)]

    def sum_column(fragment, column):
        return sum(row[column] for row in lines if fragment in row[2])

    growth = sum_column("items = append(items, x)", 0)
    copy_total = sum_column("items = p.copyList(", 1)
    clone = sum_column("return slices.Clone(items)", 1)
    if clone > copy_total:
        raise ValueError("list clone allocations exceed total list copies")
    list_storage = {
        "growth": growth,
        "copy_total": copy_total,
        "clone": clone,
        "int_pack": copy_total - clone,
        "reserve": sum_column("items = p.reserveList(t, items)", 1),
        "return_box": sum_column("return items, true", 0),
    }
    categories = {
        "list_storage": (growth + copy_total + list_storage["reserve"]
                         + list_storage["return_box"]),
        "record_storage": sum_column("row := p.rows.newRow(t.keys)", 1),
        "integer_storage": (sum_column("p.small[n] = big.NewInt(n)", 1)
                            + sum_column("p.ints.next(n)", 1)),
        "text_storage": sum_column("return t.text.boxed(s), true", 1),
    }
    if not all(categories.values()):
        raise ValueError("allocation profile is missing a document decoder category")
    # Count the root plan once, never the recursive reads of that plan.
    if plan := sum_column("plan := m.documentPlan(", 1):
        categories["schema_storage"] = plan
    if dictionaries := sum_column("dict := p.rows.newRow(nil)", 1):
        categories["dictionary_storage"] = dictionaries
    total_objects = int(total.group(1))
    # The pprof total includes benchmark setup and output outside the typed
    # document decoder. Measure decoder coverage against its two disjoint root
    # calls: schema construction followed by the document read. This keeps
    # unrelated runtime allocations from changing the decoder gate.
    read_total = sum_column("v, ok := p.read(plan)", 1)
    schema_total = categories.get("schema_storage", 0)
    decoder_objects = schema_total + read_total
    if not read_total or decoder_objects > total_objects:
        raise ValueError("allocation profile is missing a bounded decoder total")
    classified = sum(categories.values())
    if classified > decoder_objects:
        raise ValueError("allocation profile categories overlap")
    return {
        "total_objects": total_objects,
        "decoder_objects": decoder_objects,
        "categories": categories,
        "category_parts": {"list_storage": list_storage},
        "category_percent": {key: round(100 * value / decoder_objects, 3)
                             for key, value in categories.items()},
        "unclassified_objects": decoder_objects - classified,
        "process_unclassified_objects": total_objects - classified,
        "classified_percent": round(100 * classified / decoder_objects, 3),
    }


def allocation_measure(go, nativevm, bir, input_path, count, benchtime):
    env = dict(os.environ, BEE_BENCH_COMB=str(bir), BEE_BENCH_INPUT=str(input_path),
               CGO_ENABLED="0", GOFLAGS="", GOWORK="off", GOENV="off",
               GOTOOLCHAIN="local", GOPROXY="off")
    command = [str(go), "test", "-mod=vendor", "-run", "^$", "-bench",
               "^BenchmarkRuntimeProgram$", f"-benchtime={benchtime}x", f"-count={count}",
               "-benchmem"]
    run = subprocess.run(command, cwd=nativevm, env=env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    if run.returncode != 0:
        raise RuntimeError(run.stderr or run.stdout)
    rows = parse_benchmarks(run.stdout)
    if len(rows) != count:
        raise ValueError(f"expected {count} allocation samples, got {len(rows)}")
    return {
        "valid": True,
        "iterations_per_sample": benchtime,
        "stats": summarize_rows(rows, ["ns_per_op", "bytes_per_op", "allocations_per_op"]),
        "samples": rows,
        "log_sha256": digest(run.stdout.encode()),
    }


def allocation_profile(go, nativevm, bir, input_path, root, benchtime):
    profile = root / "article-allocations.pprof"
    binary = root / "article-allocation.test"
    env = dict(os.environ, BEE_BENCH_COMB=str(bir), BEE_BENCH_INPUT=str(input_path),
               CGO_ENABLED="0", GOFLAGS="", GOWORK="off", GOENV="off",
               GOTOOLCHAIN="local", GOPROXY="off")
    command = [str(go), "test", "-mod=vendor", "-run", "^$", "-bench",
               "^BenchmarkRuntimeProgram$", f"-benchtime={benchtime}x", "-count=1",
               "-benchmem", f"-memprofile={profile}", "-memprofilerate=1", "-o", str(binary)]
    run = subprocess.run(command, cwd=nativevm, env=env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    if run.returncode != 0:
        raise RuntimeError(run.stderr or run.stdout)
    rows = parse_benchmarks(run.stdout)
    if len(rows) != 1:
        raise ValueError(f"expected one profiled allocation sample, got {len(rows)}")
    listed = subprocess.run(
        [str(go), "tool", "pprof", "-alloc_objects", "-list",
         "b-lang/bvm.*(documentCursor.*read|scanTypedJSONDocument)$", str(profile)],
        cwd=nativevm, env=env, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60)
    if listed.returncode != 0:
        raise RuntimeError(listed.stderr or listed.stdout)
    parsed = parse_allocation_profile(listed.stdout)
    return {"valid": parsed["classified_percent"] >= 98,
            "iterations": benchtime, "benchmark": rows[0], **parsed,
            "profile_sha256": digest(profile.read_bytes()),
            "listing_sha256": digest(listed.stdout.encode())}


def build_programs(bvm, root):
    source = (HERE / "article_decode.bee").read_text()
    if source.count(SUMMARY_LINE) != 1:
        raise ValueError("article decoder summary line is not unique")
    decode = root / "article-decode"
    bir = root / "article-decode.bir"
    roundtrip_source = root / "article-roundtrip.bee"
    roundtrip_source.write_text(source.replace(SUMMARY_LINE, "print write_json(doc)"))
    roundtrip = root / "article-roundtrip"
    commands = [
        [bvm, "build", HERE / "article_decode.bee", "--edition", "0.38", "-o", decode],
        [bvm, "build", HERE / "article_decode.bee", "--edition", "0.38", "--target", "bir", "-o", bir],
        [bvm, "build", roundtrip_source, "--edition", "0.38", "-o", roundtrip],
    ]
    for command in commands:
        subprocess.run([str(value) for value in command], cwd=HERE, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return decode, bir, roundtrip


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", type=Path)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--go", type=Path, default=Path("go"))
    parser.add_argument("--nativevm", type=Path, default=ROOT / "b_lang" / "nativevm")
    parser.add_argument("--blocks", type=int, default=3)
    parser.add_argument("--size", type=int, default=21)
    parser.add_argument("--gc-samples", type=int, default=21)
    parser.add_argument("--allocation-samples", type=int, default=7)
    parser.add_argument("--allocation-iterations", type=int, default=21)
    parser.add_argument("--allocation-profile", action="store_true")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("the decode-only series uses the Linux peak-RSS wrapper")
    if (args.blocks < 1 or args.size < 2 or args.gc_samples < 2
            or args.allocation_samples < 2 or args.allocation_iterations < 1):
        parser.error("sample counts must preserve a warm control and a measurable tail")
    if not args.bvm.is_file() or not args.nativevm.is_dir():
        parser.error("bvm and nativevm paths must exist")
    go_version = subprocess.check_output([args.go, "version"], text=True).strip()
    if go_version != "go version go1.25.14 linux/amd64":
        parser.error("the locked allocation series requires Go 1.25.14 linux/amd64")
    model, data = fixed_article(args.browser.resolve())
    report = {
        "protocol": "qh-article-decode-1",
        "browser": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.browser,
                                           text=True).strip(),
        "go": go_version,
        "blocks": args.blocks,
        "size": args.size,
        "gc_samples": args.gc_samples,
        "allocation_samples": args.allocation_samples,
        "allocation_iterations": args.allocation_iterations,
        "input": {"sha256": digest(data), "bytes": len(data),
                  "nodes": len(model["nodes"]), "atoms": len(model["atoms"])},
        "sources": {name: digest((HERE / name).read_bytes()) for name in
                    ("article_decode.py", "article_decode.bee", "noise.py", "measure.py",
                     "dictionaries.py", "peak.c")},
        "bvm": digest(args.bvm.read_bytes()),
    }
    with args.output.open("x") as output, tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        input_path = root / "article.json"
        input_path.write_bytes(data)
        try:
            peak = root / "peak"
            subprocess.run(["cc", HERE / "peak.c", "-o", peak], check=True)
            decode, bir, roundtrip = build_programs(args.bvm.resolve(), root)
            full = subprocess.run([roundtrip], input=data, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=30)
            report["roundtrip"] = {
                "valid": full.returncode == 0 and not full.stderr
                         and json.loads(full.stdout) == model,
                "stdout": digest(full.stdout),
                "stderr": digest(full.stderr),
            }
            report["binary"] = digest(decode.read_bytes())
            report["bir"] = digest(bir.read_bytes())
            arms = {name: decode for name in ("baseline", "candidate", "control")}
            fresh = noise.compare(peak, arms, "article-decode", model, args.size,
                                  args.blocks, args.gc_samples)
            gc = fresh.pop("diagnostics")["gc"]
            expected = digest(SUMMARY)
            fresh["valid"] &= all(row["output"] == expected for row in fresh["samples"])
            gc["valid"] &= all(row["output"] == expected for row in gc["samples"])
            gc["stats"] = summarize_rows(gc["samples"], ["ns", "clock_ms", "collections"])
            report["fresh_process"] = fresh
            report["gc"] = gc
            report["allocations"] = allocation_measure(
                args.go, args.nativevm.resolve(), bir, input_path,
                args.allocation_samples, args.allocation_iterations)
            if args.allocation_profile:
                report["allocation_profile"] = allocation_profile(
                    args.go, args.nativevm.resolve(), bir, input_path, root,
                    args.allocation_iterations)
                report["allocation_profile"]["dictionary_entries"] = len(model["palette"])
            checked = ["roundtrip", "fresh_process", "gc", "allocations"]
            if args.allocation_profile:
                checked.append("allocation_profile")
            report["valid"] = all(report[key]["valid"] for key in checked)
        finally:
            json.dump(report, output, indent=2)
            output.write("\n")
    concise = {
        "valid": report["valid"],
        "roundtrip": report["roundtrip"],
        "fresh_process": {key: report["fresh_process"][key] for key in ("valid", "blocks")},
        "gc": {key: report["gc"][key] for key in
               ("valid", "wall_gc_correlation", "stats")},
        "allocations": {key: report["allocations"][key] for key in
                        ("valid", "iterations_per_sample", "stats")},
    }
    if args.allocation_profile:
        concise["allocation_profile"] = {key: report["allocation_profile"][key] for key in
                                          ("valid", "benchmark", "total_objects", "decoder_objects",
                                           "categories", "category_parts", "unclassified_objects",
                                           "process_unclassified_objects",
                                           "category_percent", "classified_percent",
                                           "dictionary_entries")}
    print(json.dumps(concise, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
