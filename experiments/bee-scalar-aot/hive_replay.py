"""Prove a sealed Hive can use prelinked Bee machine code with a Comb fallback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from check import ROOT, boundary_cases

HERE = Path(__file__).resolve().parent
AUDIT = """\
import "./rev2.bee" as policy

record Cue { start: Int, end: Int, spoken_until: Int, effect_until: Int, words: Int, effect: Bool }
let cues: List[Cue] = read_json(read_input())
assert tally(cues) <= 1000000
assert tally([c for c in cues where c.words < 0]) == 0
let issues = [policy.classify(c.start, c.end, c.spoken_until, c.effect_until, c.words, c.effect) for c in cues]
print write_typed_json(issues)
"""
FIELDS = ("start", "end", "spoken_until", "effect_until", "words", "effect")
STOCK_HIVE = "839e37fcf9994546b66357e8a9092b6bc03198d1c0b1b4a8e0f725b872b1c4f6"


def one_patch(path, before, after):
    text = path.read_text(encoding="utf-8")
    if text.count(before) != 1:
        raise ValueError(f"{path.name}: lab hook no longer matches")
    path.write_text(text.replace(before, after), encoding="utf-8")


def build_lab_engine(builder, source, root):
    tree = root / "engine"
    shutil.copytree(ROOT.parent / "b_lang/nativevm", tree)
    seed = tree / "prelinked_seed.comb"
    subprocess.run([builder, "build", source, "--edition", "0.38", "--target", "comb", "-o", seed],
                   check=True)
    (tree / "prelinked.S").write_bytes(
        subprocess.check_output([builder, "lab-scalar-asm", seed, "classify"]))
    shutil.copyfile(HERE / "prelinked.go.txt", tree / "prelinked.go")
    call_start = 'require(len(args) == len(f.Parameters), "wrong function arity")'
    one_patch(tree / "machine.go", call_start,
              call_start + "\n\tif result, ok := labAOTCall(m, f, args); ok { return result }")
    loop_start = "condition = rest[0]\n\t}\n\to := newObject()"
    one_patch(tree / "machine.go", loop_start,
              "condition = rest[0]\n\t}\n\tif key == nil && condition == nil {"
              "\n\t\tif result, ok := labAOTEach(m, s, source, names, value); ok { return result }\n\t}"
              "\n\to := newObject()")
    one_patch(tree / "main.go", "func main() { os.Exit(run()) }",
              "func main() { status := run(); labAOTReport(); os.Exit(status) }")
    engine = root / "aot-engine"
    subprocess.run(["go", "build", "-buildvcs=false", "-mod=vendor", "-trimpath", "-o", engine, "."],
                   cwd=tree, env={**os.environ, "CGO_ENABLED": "1", "GOTOOLCHAIN": "local"}, check=True)
    return engine


def encode(rows):
    return json.dumps([dict(zip(FIELDS, row, strict=True)) for row in rows], separators=(",", ":")).encode()


def replay(engine, artifact, rows, recipient, *, trace, batch=False):
    env = {"PATH": "", "HOME": str(recipient), "BPACK_CACHE": str(recipient / "cache")}
    if trace:
        env["BEE_AOT_LAB_TRACE"] = "1"
    if batch:
        env["BEE_AOT_LAB_BATCH"] = "1"
    result = subprocess.run([engine, "run", artifact], input=encode(rows), cwd=recipient,
                            env=env, capture_output=True, check=True, timeout=30)
    return json.loads(result.stdout), result.stderr.decode()


def benchmark(engines, artifact, cases, recipient, pairs):
    rows, expected = map(list, zip(*(cases * 5)[:25000], strict=True))
    payload = encode(rows)
    env = {"PATH": "", "HOME": str(recipient), "BPACK_CACHE": str(recipient / "cache")}
    durations = {name: [] for name in engines}
    rng = random.Random(1729)
    for _ in range(pairs):
        order = list(durations)
        rng.shuffle(order)
        for name in order:
            start = perf_counter_ns()
            run_env = {**env, "BEE_AOT_LAB_BATCH": "1"} if name == "batch" else env
            result = subprocess.run([engines[name], "run", artifact], input=payload, cwd=recipient,
                                    env=run_env, capture_output=True, check=True, timeout=30)
            duration_ms = (perf_counter_ns() - start) / 1e6
            assert not result.stderr and json.loads(result.stdout) == expected
            durations[name].append(duration_ms)
    print("25,000 cues, median end-to-end ms:", {
        name: round(statistics.median(values), 2) for name, values in durations.items()})
    for candidate in ("prelinked", "batch"):
        paired = [stock - lab for stock, lab in zip(durations["stock"], durations[candidate], strict=True)]
        print(f"{candidate} won {sum(diff > 0 for diff in paired)}/{pairs} pairs; "
              f"paired median improvement {statistics.median(paired):.2f} ms")


def proof(builder, pairs=0):
    with tempfile.TemporaryDirectory(prefix="bee-hive-aot-") as directory:
        root = Path(directory)
        author = root / "author"
        recipient = root / "recipient"
        author.mkdir()
        recipient.mkdir()
        source, policy = author / "native-audit.bee", author / "rev2.bee"
        source.write_text(AUDIT, encoding="utf-8")
        original = (ROOT / "subtitle-maintenance/rev2.bee").read_text(encoding="utf-8")
        policy.write_text(original, encoding="utf-8")
        old, revised = recipient / "original.hive", recipient / "different.hive"
        for artifact, code in ((old, original), (revised, original.replace('"ok"', '"changed"'))):
            policy.write_text(code, encoding="utf-8")
            subprocess.run([builder, "build", source, "--edition", "0.38", "--target", "hive", "-o", artifact],
                           check=True)
        assert hashlib.sha256(old.read_bytes()).hexdigest() == STOCK_HIVE
        policy.write_text(original, encoding="utf-8")
        computed = recipient / "computed-argument.hive"
        source.write_text(AUDIT.replace("policy.classify(c.start,", "policy.classify(c.start + 1,"),
                          encoding="utf-8")
        subprocess.run([builder, "build", source, "--edition", "0.38", "--target", "hive", "-o", computed],
                       check=True)
        stock = Path(shutil.copy2(builder, recipient / "stock"))
        lab = Path(shutil.copy2(build_lab_engine(builder, policy, root), recipient / "lab"))
        shutil.rmtree(author)
        shutil.rmtree(root / "engine")

        cases = list(boundary_cases(2))
        rows, expected = map(list, zip(*cases, strict=True))
        assert replay(stock, old, rows, recipient, trace=False) == (expected, "")
        assert replay(lab, old, rows, recipient, trace=True) == (
            expected, f"bee-aot-lab native={len(rows)} fallback=0 batches=0\n")
        assert replay(lab, old, rows, recipient, trace=True, batch=True) == (
            expected, f"bee-aot-lab native={len(rows)} fallback=0 batches=2\n")
        # A matched function can decline an input without changing the result.
        large = [(2**70, 2**70 + 1000, 0, 0, 1, False), (20, 2000, 0, 0, 1, False)]
        assert replay(stock, old, large, recipient, trace=False) == (["ok", "ok"], "")
        assert replay(lab, old, large, recipient, trace=True) == (
            ["ok", "ok"], "bee-aot-lab native=1 fallback=1 batches=0\n")
        assert replay(lab, old, large, recipient, trace=True, batch=True) == (
            ["ok", "ok"], "bee-aot-lab native=1 fallback=1 batches=0\n")
        # Refuse the whole batch even if an earlier chunk already succeeded.
        late = rows + large
        assert replay(lab, old, late, recipient, trace=True, batch=True) == (
            expected + ["ok", "ok"],
            f"bee-aot-lab native={len(rows)+1} fallback=1 batches=0\n")
        # Changing a literal does not run code compiled for the earlier policy.
        assert replay(lab, revised, large, recipient, trace=True, batch=True) == (
            ["changed", "changed"], "bee-aot-lab native=0 fallback=0 batches=0\n")
        # A computed argument must still run through ordinary expression evaluation.
        small = rows[:8]
        actual, message = replay(stock, computed, small, recipient, trace=False)
        assert not message
        assert replay(lab, computed, small, recipient, trace=True, batch=True) == (
            actual, "bee-aot-lab native=8 fallback=0 batches=0\n")
        assert hashlib.sha256(old.read_bytes()).hexdigest() == STOCK_HIVE
        print(f"Same Hive {STOCK_HIVE}; {len(rows)} compiled calls; large-Int and changed-policy fallbacks passed")
        if pairs:
            benchmark({"stock": stock, "prelinked": lab, "batch": lab}, old, cases, recipient, pairs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--pairs", type=int, default=0, help="optionally measure this many pairs")
    args = parser.parse_args()
    if args.pairs < 0:
        parser.error("pair count cannot be negative")
    if sys.platform != "linux" or platform.machine() != "x86_64":
        parser.error("this experiment needs Linux x86-64, Go with cgo, and a C toolchain")
    proof(args.bvm.resolve(strict=True), args.pairs)
