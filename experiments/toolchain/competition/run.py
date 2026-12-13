"""A Darwin supplement to the frozen invoice task. No historical results are modified."""
import argparse
import hashlib
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TASK = ROOT / "experiments/bee-rust-replacement"
FROZEN = ROOT / "experiments/stream-ledger/frozen.sha256"
VM = "b_lang/nativevm"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def frozen_driver():
    hashes = {}
    for line in FROZEN.read_text().splitlines():
        expected, name = line.split("  ", 1)
        if sha(TASK / name) != expected:
            raise ValueError(f"source differs from stream-ledger registration: {name}")
        hashes[name] = expected
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("invoice", TASK / "compare.py")
    invoice = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(invoice)
    return invoice, hashes


def build(work, revision, json_c):
    archive = subprocess.check_output(["git", "archive", revision, VM], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        source.extractall(work, filter="data")
    env = dict(os.environ, CGO_ENABLED="0", GOTOOLCHAIN="local", GOPROXY="off",
               CLANG_MODULE_CACHE_PATH=str(work / "clang-cache"))

    def compile_binary(*args, cwd=work):
        subprocess.run(args, cwd=cwd, env=env, check=True)

    go = ["go", "build", "-trimpath", "-buildvcs=false"]
    bvm, pure = work / "bvm", work / "pure"
    for path, tags in [(bvm, []), (pure, ["-tags", "bee_pure_runner"])]:
        compile_binary(*go, "-mod=vendor", "-ldflags", "-s -w", *tags,
                       "-o", path, ".", cwd=work / VM)
    binaries = {}
    for name, file, runner in [
        ("bee_list", "rollup.bee", []),
        ("bee_summary", "rollup-summary.bee", []),
        ("bee_pure", "rollup-summary.bee", ["--runner-sha256", sha(pure), pure]),
    ]:
        binaries[name] = work / name
        compile_binary(bvm, "build", TASK / file, "--edition", "0.38",
                       "--target", "native", "-o", binaries[name], *runner)
    for method in ["bulk", "stream"]:
        name = "go_" + method
        binaries[name] = work / name
        compile_binary(*go, "-ldflags", f"-s -w -X main.method={method}",
                       "-o", binaries[name], HERE / "invoice.go")
    binaries["c"] = work / "invoices-c"
    compile_binary("cc", "-std=c11", "-O3", "-Wall", "-Wextra", "-Werror",
                   "-I" + str(json_c / "include"), HERE / "invoice.c",
                   json_c / "lib/libjson-c.a", "-Wl,-dead_strip,-x,-S", "-o", binaries["c"])
    binaries["swift"] = work / "invoices-swift"
    compile_binary("swiftc", "-O", "-whole-module-optimization", "-Xlinker", "-dead_strip",
                   "-Xlinker", "-x", "-Xlinker", "-S", "-module-cache-path", work / "swift-cache",
                   HERE / "invoice.swift", "-o", binaries["swift"])
    return binaries


def extra_checks(invoice, work, binaries):
    # Higher totals than IEEE-754 can represent exactly, escaped status,
    # shuffled keys and a small set of extra shape/required-field probes.
    meter = invoice.build_meter(work)
    data = work / "extra.json"
    n = 9009
    row = b'{"status":"se\\u0074tled","amount_cents":999999999999}'
    data.write_bytes(b"[" + b",".join([row] * n) + b"]")
    for binary in binaries.values():
        invoice.accepted(invoice.observe(meter, binary, data, work),
                         dict(rows=n, settled_count=n, settled_cents=n * 999999999999,
                              pending_count=0, pending_cents=0))
    rejected = [b"null", b"{}", b"[null]", b'[{"amount_cents":0}]',
                b'[{"amount_cents":true,"status":"pending"}]',
                b'[{"amount_cents":null,"status":"pending"}]']
    for case in rejected:
        data.write_bytes(case)
        for name, binary in binaries.items():
            code, out, err, _ = invoice.observe(meter, binary, data, work)
            if code != 1 or out or not err:
                raise ValueError((name, case, code, out, err))
    return len(rejected) + 1


def measure(invoice, binaries, rows):
    # The unmodified Linux driver calls wait4's raw units KiB. Darwin returns
    # bytes. Preserve raw numbers and correct the field name before publishing.
    result = invoice.compare(binaries, rows, 7)
    if result["distinct_acceptance_cases"] != 11 or len(result["samples"]) != 7:
        raise ValueError("incomplete trial")
    for sample in result["samples"]:
        if sorted(sample["order"]) != sorted(binaries):
            raise ValueError("incomplete arm set")
        for arm in binaries:
            metrics = sample[arm]
            metrics["peak_rss_bytes"] = metrics.pop("peak_process_rss_kib")
            if not all(math.isfinite(value) and value > 0 for value in metrics.values()):
                raise ValueError("invalid meter output")
    result["medians"] = {
        arm: {key: statistics.median(sample[arm][key] for sample in result["samples"])
              for key in ["completion_ms", "peak_rss_bytes"]}
        for arm in binaries
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--json-c", type=Path, default=Path("/opt/homebrew/opt/json-c"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "darwin" or not __debug__:
        parser.error("Darwin and enabled Python assertions are required")
    if args.out.exists():
        parser.error("choose a fresh result path")
    revision = command("git", "rev-parse", "--verify", args.revision + "^{commit}")
    invoice, hashes = frozen_driver()
    json_c = args.json_c.resolve()
    result = dict(vm_revision=revision, vm_tree=command("git", "rev-parse", revision + ":" + VM),
                  frozen=hashes, sources={p.name: sha(p) for p in [Path(__file__), *sorted(HERE.glob("invoice.*"))]},
                  platform=platform.platform(), python=platform.python_version(), go=command("go", "version"),
                  swift=command("swiftc", "--version"), cc=command("cc", "--version").splitlines()[0],
                  json_c_archive_sha256=sha(json_c / "lib/libjson-c.a"),
                  json_c_version=next(line.split()[-1] for line in
                                      (json_c / "lib/pkgconfig/json-c.pc").read_text().splitlines()
                                      if line.startswith("Version:")), trials=[])
    with tempfile.TemporaryDirectory(prefix="invoice-") as directory:
        work = Path(directory)
        binaries = build(work, revision, json_c)
        result["executables_sha256"] = {name: sha(path) for name, path in binaries.items()}
        result["additional_checks_per_binary"] = extra_checks(invoice, work, binaries)
        for rows in (25000, 1000000):
            print(f"Checking and measuring {rows} rows", flush=True)
            trial = measure(invoice, binaries, rows)
            result["trials"].append(trial)
            print(json.dumps(trial["medians"], indent=2), flush=True)
    with args.out.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")


if __name__ == "__main__":
    main()
