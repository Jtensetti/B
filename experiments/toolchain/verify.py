"""Exercise the standalone Bee compiler, its descendants and exact restoration."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


BOOTSTRAP = Path(__file__).resolve().parents[2] / "bootstrap"
SUFFIX = ".exe" if os.name == "nt" else ""
EDITION = ("--edition", "0.39-preview")
PREVIEW = (*EDITION, "--frontend", "bee")
DATA = b"3,5\n7,2\n"
EXPECTED = b"[69,45]\n114\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def run(root, *command, stdin=b"", code=0, stdout=b""):
    """Never use the developer's PATH, Bee cache, compiler settings or stdin."""
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        env.update(PATH="", HOME=temp, USERPROFILE=temp, TMPDIR=temp, TEMP=temp, TMP=temp,
                   NO_EMOJI="1", BPACK_CACHE=str(Path(temp) / "cache"))
        result = subprocess.run(command, input=stdin, env=env, cwd=root,
                                capture_output=True, timeout=120)
    if (result.returncode != code or (stdout is not None and result.stdout != stdout)
            or (not code and result.stderr)):
        raise RuntimeError(f"{command} returned {result.returncode}, "
                           f"stdout {result.stdout[:300]!r}, stderr {result.stderr[:300]!r}")
    return result


def package(root, engine, compiler, runner, tool, check_pins=False):
    hive_sha, runner_sha = sha(compiler), sha(runner)

    def provision(hive_pin, runner_pin, code, output=tool):
        return run(root, engine, "toolchain", "--expect-sha256", hive_pin, compiler, output,
                   "--runner-sha256", runner_pin, runner, code=code)

    if check_pins:
        for pins in (("0" * 64, runner_sha), (hive_sha, "0" * 64)):
            refusal = provision(*pins, 1)
            require(b"SHA-256 mismatch" in refusal.stderr and not tool.exists(),
                    "bad input pin must prevent publication")
        existing = root / ("protected" + SUFFIX)
        existing.write_bytes(b"keep")
        provision(hive_sha, runner_sha, 1, existing)
        require(existing.read_bytes() == b"keep", "provisioning overwrote a file")
    provision(hive_sha, runner_sha, 0)
    require(tool.read_bytes().startswith(runner.read_bytes()), "unexpected runner bytes")


def diagnostic(root, tool, expected):
    result = run(root, tool, "check", "--json", "bad.bee", code=1, stdout=None)
    doc = json.loads(result.stdout)
    require(not result.stderr and doc.get("error") == expected and doc.get("line") == 2,
            f"wrong diagnostic from {tool.name}: {doc}")


def exercise(root, tool, reference):
    """Check observable behavior as well as deterministic build products."""
    run(root, tool, "check", "quote.bee")
    checked = run(root, tool, "check", "--json", "quote.bee", *PREVIEW, stdout=None)
    require(json.loads(checked.stdout) == {"ok": True}, "unexpected check response")
    diagnostic(root, tool, "E_NAME")
    for options in ((), PREVIEW):
        run(root, tool, "run", "quote.bee", *options, stdin=DATA, stdout=EXPECTED)

    products = {}
    for target, suffix in (("comb", ".comb"), ("hive", ".hive"), ("native", SUFFIX)):
        output = root / ("quote-" + tool.stem + suffix)
        flags = PREVIEW if target == "comb" else ()
        run(root, tool, "build", "quote.bee", *flags, "--target", target, "-o", output)
        if target == "comb":
            require(output.read_bytes() == reference.read_bytes(), "quote Comb differs from seed")
        elif target == "hive":
            run(root, tool, "run", output, stdin=DATA, stdout=EXPECTED)
            run(root, tool, "run", "--expect-sha256", sha(output), output, stdin=DATA, stdout=EXPECTED)
            run(root, tool, "run", "--expect-sha256", "0" * 64, output, stdin=DATA, code=1)
        else:
            run(root, output, stdin=DATA, stdout=EXPECTED)
        products[target] = sha(output)
    return products


def controls(root, engine, runner, tool):
    original = root / "compiler.bee"
    changed = root / "changed.bee"
    changed.write_bytes(original.read_bytes().replace(b'"E_NAME"', b'"E_UNBOUND"'))
    require(sha(changed) != sha(original), "missing diagnostic in compiler source")
    mutant = root / ("mutant" + SUFFIX)
    run(root, tool, "rebuild", changed, "-o", mutant)
    require(sha(mutant) != sha(tool), "edited compiler produced an unchanged tool")
    diagnostic(root, mutant, "E_UNBOUND")
    diagnostic(root, tool, "E_NAME")

    occupied = root / ("occupied" + SUFFIX)
    occupied.write_bytes(b"keep this output")
    run(root, tool, "rebuild", original, "-o", occupied, code=1)
    require(occupied.read_bytes() == b"keep this output", "rebuild overwrote a file")

    # A valid Preview program that always emits malformed compiler output.
    source = root / "broken.bee"
    source.write_bytes(b'print "invalid comb"\n')
    hive = root / "broken.hive"
    run(root, engine, "build", source, *EDITION, "--target", "hive", "-o", hive)
    broken = root / ("broken" + SUFFIX)
    run(root, tool, "rebuild", source, "-o", broken, code=1)
    require(not broken.exists(), "rebuild published a broken compiler")
    package(root, engine, hive, runner, broken)
    for flags in ((), PREVIEW):
        for action in ("build", "check", "run"):
            output = root / "unwanted.comb"
            options = ("--target", "comb", "-o", output) if action == "build" else ()
            failed = run(root, broken, action, "quote.bee", *flags, *options, code=1, stdin=DATA)
            require(failed.stderr.startswith(b"E_BIR:") and not output.exists(),
                    f"{action} must reject the compiler output: {failed.stderr[:200]!r}")
    return {"edited_tool_sha256": sha(mutant), "edited_diagnostic": "E_UNBOUND",
            "broken_compiler_refused": True, "bad_pins_refused": True, "overwrite_refused": True}


def verify(engine, runner, compiler, out):
    product = out / ("bee" + SUFFIX)
    report = out / "toolchain.json"
    require(not any(p.exists() or p.is_symlink() for p in (product, report)), "use new output paths")
    with tempfile.TemporaryDirectory(prefix="bee-verify-") as work:
        root = Path(work) / "sources"
        root.mkdir()
        source = root / "compiler.bee"
        shutil.copyfile(BOOTSTRAP / "compiler.bee", source)
        shutil.copyfile(BOOTSTRAP / "quote.bee", root / "quote.bee")
        (root / "bad.bee").write_bytes(b"print 1\nprint missing\n")
        reference = root / "reference.comb"
        run(root, engine, "build", "quote.bee", *EDITION, "--target", "comb", "-o", reference)
        tools = [Path(work) / (name + SUFFIX) for name in ("bee", "bee2", "bee3", "restored")]
        first, second, third, restored = tools
        package(root, engine, compiler, runner, first, check_pins=True)
        for previous, following in ((first, second), (second, third)):
            run(root, previous, "rebuild", source, "-o", following)
            require(following.read_bytes() == first.read_bytes(), "rebuild changed tool bytes")

        products = [exercise(root, tool, reference) for tool in (first, second, third)]
        snapshot = root / "tool.hive"
        run(root, engine, "recover", third, "-o", snapshot, "--executable-snapshot", "--compress",
            "--expect-sha256", sha(third))
        third_bytes = third.read_bytes()
        third.unlink()
        run(root, engine, "export-native", snapshot, "-o", restored, "--expect-sha256", sha(snapshot))
        require(restored.read_bytes() == third_bytes, "restored compiler differs")
        products.append(exercise(root, restored, reference))
        require(all(p == products[0] for p in products), "application changed across generations")
        receipt = {"engine_sha256": sha(engine), "runner_sha256": sha(runner),
                   "compiler_hive_sha256": sha(compiler), "compiler_source_sha256": sha(source),
                   "tool_bytes": first.stat().st_size, "tool_sha256": sha(first),
                   "rebuilds": [sha(second), sha256(third_bytes).hexdigest()],
                   "snapshot_sha256": sha(snapshot), "restored_sha256": sha(restored),
                   "quote_sha256": products[0], "controls": controls(root, engine, runner, second)}
        with product.open("xb") as stream:
            stream.write(first.read_bytes())
        shutil.copymode(first, product)
        require(sha(product) == receipt["tool_sha256"], "copy changed tool bytes")
        with report.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(receipt, stream, indent=2)
            stream.write("\n")
        print(json.dumps(receipt))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "runner", "compiler", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    verify(**{k: path.resolve(strict=True) for k, path in vars(parser.parse_args()).items()})


if __name__ == "__main__":
    main()
