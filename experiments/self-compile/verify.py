"""Check the Bee compiler's fixed point using only a seed bvm and Python's stdlib.

Subprocesses get fresh work directories, private caches and no tools on PATH.
These are reproducibility checks, not an OS sandbox. Run only trusted inputs.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
COMPILER = HERE.parents[1] / "bootstrap" / "compiler.bee"
CASES = HERE / "cases.json"
REGRESSIONS = HERE / "regressions.json"
GENERATOR = HERE / "generate.bee"
CASES_SHA256 = "fdf6ac0791e293ce2d55e1fb9b0bb190643d4a2f390aa0500baf99dae8582026"
EDITION = "0.39-preview"


def receipt(raw):
    return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def environment(root):
    work = str(root)
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(PATH="", NO_EMOJI="1", HOME=work, USERPROFILE=work, TMPDIR=work,
               TMP=work, TEMP=work, BPACK_CACHE=str(root / "cache"))
    return env


def invoke(engine, artifact, *, target=None, extension="comb", stdin=b"", reject=False):
    """Each run sees only the artifact under test, never a previous output or source."""
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        env = environment(root)
        if target:
            (root / "app.bee").write_bytes(artifact)
            product = root / ("app." + target)
            args = ["build", "app.bee", "--edition", EDITION, "--target", target, "-o", product.name]
        else:
            program = root / ("app." + extension)
            program.write_bytes(artifact)
            args = ["run", program.name]
        proc = subprocess.run([engine, *args], input=stdin, env=env, cwd=root,
                              capture_output=True, timeout=120)
        if reject:
            require(proc.returncode == 1 and proc.stderr.startswith(b"E_") and
                    not proc.stdout and not product.exists(), "seed failed to reject cleanly")
            return
        require(proc.returncode == 0 and not proc.stderr,
                f"{args[0]} exited {proc.returncode}: {proc.stderr[:500]!r}")
        if target:
            require(not proc.stdout, "unexpected seed build output")
            return product.read_bytes()
        return proc.stdout


def check_output(raw, source, error=None):
    require(raw.endswith(b"\n") and raw.count(b"\n") == 1, "expected one JSON line")
    doc = json.loads(raw.decode("utf-8"))
    require(isinstance(doc, dict), "expected a JSON object")
    if error is not None:
        line = doc.get("line")
        require(doc.get("error") == error and type(line) is int and
                1 <= line <= len(source.splitlines()) and
                "statements" not in doc and "schema" not in doc,
                f"expected {error} with source line, got {raw[:250]!r}")
    else:
        require(doc.get("schema") == "bir" and doc.get("version") == 2 and
                doc.get("execution_rules") == 1 and doc.get("language_edition") == EDITION and
                isinstance(doc.get("statements"), list) and doc["statements"] and "error" not in doc,
                f"expected Preview Comb v2, got {raw[:250]!r}")


def check_case(engine, compiler, hive, case):
    source = case["source"].encode()
    output = invoke(engine, compiler, stdin=source)
    sealed = invoke(engine, hive, extension="hive", stdin=source)
    require(output == sealed, "G2 and seed Hive produced different bytes")
    check_output(output, source, case.get("error"))
    if "error" in case:
        # The seed and bootstrap parsers need not use the same diagnostic names.
        invoke(engine, source, target="comb", reject=True)
    else:
        reference = invoke(engine, source, target="comb")
        require(reference == output, "output differs from the original compiler's Comb")
        for label, comb in (("seed", reference), ("Bee", output)):
            result = invoke(engine, comb, stdin=case["stdin"].encode())
            require(result == case["stdout"].encode(), f"wrong {label} stdout: {result[:250]!r}")
    return receipt(output)


def compare_generated(engine, compiler, report):
    """The self-compiled Bee generator exercises every ordered pair of eight expressions."""
    source = GENERATOR.read_bytes()
    generator = invoke(engine, compiler, stdin=source)
    require(generator == invoke(engine, source, target="comb"), "generator Comb differs")
    batches = []
    statements = set()
    for i in range(8):
        batch = invoke(engine, generator, stdin=str(i).encode())
        lines = batch.splitlines()
        require(len(lines) == 128 and all(line.startswith(b"print ") for line in lines),
                f"generator batch {i} is incomplete")
        statements.update(lines)
        result = invoke(engine, compiler, stdin=batch)
        reference = invoke(engine, batch, target="comb")
        require(result == reference, f"generated Comb differs in batch {i}")
        output = invoke(engine, result)
        require(len(output.splitlines()) == len(lines) and output == invoke(engine, reference),
                f"wrong generated output in batch {i}")
        batches.append(dict(source=receipt(batch), comb=receipt(result), stdout=receipt(output)))
    report["generated"] = dict(generator=receipt(generator), expressions=8 * 128,
                               distinct=len(statements), batches=batches)
    require(len(statements) == 1024, "generator repeated a test expression")


def standalone(engine, runner, hive, source, expected, report):
    """Check that the compiler survives the loss of the toolchain and executable."""
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        suffix = ".exe" if os.name == "nt" else ""
        app = root / ("compiler" + suffix)
        recovered = root / ("recovered" + suffix)
        portable = root / "compiler.hive"
        frozen = root / "frozen.hive"
        portable.write_bytes(hive)

        def run(*args, stdin=b""):
            proc = subprocess.run(args, cwd=root, env=environment(root), input=stdin,
                                  capture_output=True, timeout=120)
            require(proc.returncode == 0 and not proc.stderr,
                    f"standalone command failed: {proc.stderr[:500]!r}")
            return proc.stdout

        runner_info = receipt(runner.read_bytes())
        run(engine, "pack", "--expect-sha256", receipt(hive)["sha256"], portable, app,
            "--runner-sha256", runner_info["sha256"], runner)
        portable.unlink()
        original = receipt(app.read_bytes())
        run(engine, "recover", app, "-o", frozen, "--executable-snapshot", "--compress",
            "--expect-sha256", original["sha256"])
        app.unlink()
        snapshot = receipt(frozen.read_bytes())
        run(engine, "export-native", frozen, "-o", recovered,
            "--expect-sha256", snapshot["sha256"])
        frozen.unlink()
        require(receipt(recovered.read_bytes()) == original, "restored executable changed")
        result = run(recovered, stdin=source)
        require(result == expected, "compiler on the restored pure runner disagrees")
        report["standalone"] = dict(runner=runner_info, compiler=original,
                                    snapshot=snapshot, output=receipt(result))


def verify(engine, report, runner=None):
    source = COMPILER.read_bytes()
    fixtures = CASES.read_bytes()
    report.update(engine=receipt(engine.read_bytes()), source=receipt(source),
                  fixtures=receipt(fixtures), stages={})
    require(report["fixtures"]["sha256"] == CASES_SHA256, "registered cases.json digest mismatch")
    cases = json.loads(fixtures.decode("utf-8"))
    report["registered"] = len(cases)
    cases.extend(json.loads(REGRESSIONS.read_bytes()))
    for extension in sorted(HERE.glob("extra-*.json")):
        cases.extend(json.loads(extension.read_bytes()))
    require(len({case["name"] for case in cases}) == len(cases), "duplicate case name")
    require(any("error" not in case for case in cases), "missing valid program")
    probe = next((case for case in cases if case.get("error") == "E_NAME"), None)
    require(probe is not None, "missing E_NAME mutation probe")

    def stage(name, *args, **kwargs):
        start = time.perf_counter()
        raw = invoke(engine, *args, **kwargs)
        report["stages"][name] = dict(receipt(raw), seconds=round(time.perf_counter() - start, 6))
        return raw

    seed = stage("seed_comb", source, target="comb")
    hive = stage("seed_hive", source, target="hive")
    require(len(hive) <= 64 * 1024, "seed Hive exceeds 64 KiB")
    first = stage("g1", seed, stdin=source)
    check_output(first, source)
    require(seed == first, "original and self-generated compiler bytes differ")
    if runner:
        standalone(engine, runner, hive, source, first, report)
    sealed = stage("g1_from_hive", hive, extension="hive", stdin=source)
    require(first == sealed, "seed Hive and seed Comb disagree")
    second = stage("g2", first, stdin=source)
    require(first == second, "G1 and G2 differ")
    third = stage("g3", second, stdin=source)
    require(second == third, "G2 and G3 differ")

    # A constant emitter that returns the original compiler cannot pass this test.
    changed = source.replace(b'"E_NAME"', b'"E_UNKNOWN"')
    require(changed != source, "missing E_NAME literal in compiler")
    mutant = stage("mutant", second, stdin=changed)
    check_output(mutant, changed)
    require(mutant != second, "compiler ignored its source change")
    test = probe["source"].encode()
    check_output(invoke(engine, mutant, stdin=test), test, "E_UNKNOWN")
    check_output(invoke(engine, second, stdin=test), test, "E_NAME")
    report["mutation_probe"] = probe["name"]

    checks = report["checks"] = []
    for case in cases:
        row = {"name": case["name"], "expected": case.get("error", "accept")}
        checks.append(row)
        try:
            row["output"] = check_case(engine, second, hive, case)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            row["failure"] = str(exc)
    failures = sum("failure" in row for row in checks)
    require(not failures, f"{failures}/{len(checks)} programs failed")
    compare_generated(engine, second, report)
    return hive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--runner", type=Path, help="also restore a compiler with the pure runner")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--save-hive", type=Path, help="write the verified Hive to a new file")
    args = parser.parse_args()
    engine = args.engine.resolve(strict=True)
    runner = args.runner.resolve(strict=True) if args.runner else None
    if args.out and args.out.resolve() in (engine, runner, COMPILER, CASES, REGRESSIONS, GENERATOR, *HERE.glob("extra-*.json"), Path(__file__).resolve()):
        parser.error("--out must be separate from verification inputs")
    if args.save_hive and args.out and args.save_hive.resolve() == args.out.resolve():
        parser.error("--save-hive and --out must be different files")
    start = time.perf_counter()
    report = {"edition": EDITION, "system": platform.system(), "machine": platform.machine(),
              "passed": False}
    try:
        hive = verify(engine, report, runner)
        if args.save_hive:
            with args.save_hive.open("xb") as file:
                file.write(hive)
        report["passed"] = True
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        report["failure"] = str(exc)
    report["seconds"] = round(time.perf_counter() - start, 6)
    result = json.dumps(report, indent=2)
    if args.out:
        args.out.write_bytes((result + "\n").encode())
    print(result)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
