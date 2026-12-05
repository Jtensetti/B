"""Public engineering comparison of the same invoice amount-range migration."""
import argparse
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from compare import oracle


OLD_LIMIT = 10**12
NEW_LIMIT = 10**20
HERE = Path(__file__).resolve().parent


def change(text, before, after, count=1):
    if text.count(before) != count:
        raise ValueError(f"baseline changed: expected {count} occurrences of {before!r}")
    return text.replace(before, after)


def changed_lines(before, after):
    return sum(max(j - i, l - k) for op, i, j, k, l in
               SequenceMatcher(a=before.splitlines(), b=after.splitlines(), autojunk=False).get_opcodes()
               if op != "equal")


def input_cases():
    def row(amount, status="settled"):
        return {"amount_cents": amount, "status": status}
    valid = {
        "empty": [], "zero": [row(0)], "old boundary": [row(OLD_LIMIT), row(250, "pending"), row(55)],
        "adjacent to old limit": [row(OLD_LIMIT + 1)],
        "just above signed 64-bit": [row(2**63)],
        "total above signed 64-bit": [row(2**62), row(2**62)],
        "new maximum and exact totals": [row(NEW_LIMIT), row(NEW_LIMIT - 1), row(NEW_LIMIT, "pending")],
    }
    for name, rows in valid.items():
        expanded_only = any(r["amount_cents"] > OLD_LIMIT for r in rows)
        result = oracle(rows)
        yield name, json.dumps(rows).encode(), None if expanded_only else result, result
    for name, raw in {
        "missing amount": b'[{"status":"settled"}]',
        "text amount": b'[{"amount_cents":"1","status":"settled"}]',
        "fractional amount": b'[{"amount_cents":1.5,"status":"settled"}]',
        "negative amount": b'[{"amount_cents":-1,"status":"settled"}]',
        "bool amount": b'[{"amount_cents":true,"status":"settled"}]',
        "unexpected status": b'[{"amount_cents":1,"status":"void"}]',
        "trailing input": b'[] []',
        "above new maximum": json.dumps([row(NEW_LIMIT + 1)]).encode(),
    }.items():
        yield name, raw, None, None


def verify(result, expected, arm, case):
    if expected is None:
        if result.returncode != 1 or result.stdout or not result.stderr:
            raise AssertionError((arm, case, result))
    else:
        if result.returncode != 0 or result.stderr:
            raise AssertionError((arm, case, result))
        report = json.loads(result.stdout)
        if report != expected or any(type(value) is not int for value in report.values()):
            raise AssertionError((arm, case, result))


def compare_migration(engine, cargo, toolchain):
    bee = (HERE / "rollup.bee").read_text(encoding="utf-8")
    rust = (HERE / "baseline/src/main.rs").read_text(encoding="utf-8")
    bee_new = change(bee, str(OLD_LIMIT), str(NEW_LIMIT))
    rust_prepared = change(rust, ": i64,", ": i128,", count=3)
    rust_new = change(rust_prepared, f"{OLD_LIMIT:_}", f"{NEW_LIMIT:_}")
    with tempfile.TemporaryDirectory(prefix="invoice-amount-migration-") as directory:
        root = Path(directory)
        recipient = root / "recipient"
        recipient.mkdir()
        (recipient / "bvm").write_bytes(engine.read_bytes())
        (recipient / "bvm").chmod(0o700)
        cargo_target = root / "cargo-target"

        variants = (("old", bee, rust), ("wide", bee_new, rust_new), ("already-i128", None, rust_prepared))
        for label, bee_source, rust_source in variants:
            project = root / label
            project.mkdir()
            if bee_source is not None:
                src = project / "rollup.bee"
                src.write_text(bee_source, encoding="utf-8")
                hive = recipient / f"bee-{label}.hive"
                subprocess.run([engine, "build", src, "--target", "hive", "--edition", "0.39-preview",
                                "-o", hive], check=True, timeout=90, cwd=project)
                subprocess.run([engine, "pack", hive, recipient / f"bee-{label}"], check=True, timeout=90)
                subprocess.run([engine, "verify", "--no-declared-externals", hive], check=True, timeout=90,
                               capture_output=True)
            rust_project = project / "rust"
            shutil.copytree(HERE / "baseline", rust_project)
            (rust_project / "src/main.rs").write_text(rust_source, encoding="utf-8")
            subprocess.run([cargo, f"+{toolchain}", "build", "--release", "--locked", "--offline",
                            "--target-dir", cargo_target], check=True, cwd=rust_project, timeout=240,
                           stdout=sys.stderr)
            exe = cargo_target / "release" / "invoice-rollup-reference"
            shutil.copy2(exe, recipient / f"rust-{label}")
            shutil.rmtree(project)
        shutil.rmtree(cargo_target)

        paths = {
            f"{arm}-{label}": recipient / f"{stem}-{label}{suffix}"
            for arm, stem, suffix in (("bee", "bee", ""), ("hive", "bee", ".hive"), ("rust", "rust", ""))
            for label in ("old", "wide")
        }
        paths["rust-already-i128"] = recipient / "rust-already-i128"
        prior = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}
        cases = tuple(input_cases())
        environment = {"PATH": "", "HOME": str(recipient)}
        for name, data, old, wide in cases:
            for arm, path in paths.items():
                command = [recipient / "bvm", "run", path] if arm.startswith("hive-") else [path]
                result = subprocess.run(command, input=data, capture_output=True, timeout=30,
                                        cwd=recipient, env=environment)
                verify(result, wide if arm.endswith("-wide") else old, arm, name)
        if any(hashlib.sha256(path.read_bytes()).hexdigest() != prior[name] for name, path in paths.items()):
            raise AssertionError("an accepted artifact changed during replay")

    return {"case_count": len(cases), "checks": len(cases) * len(paths), "old_maximum_cents": OLD_LIMIT,
            "new_maximum_cents": NEW_LIMIT,
            "changed_application_lines": {"bee": changed_lines(bee, bee_new),
                                          "rust": changed_lines(rust, rust_new),
                                          "rust_if_already_i128": changed_lines(rust_prepared, rust_new)},
            "changed_application_files": {"bee": 1, "rust": 1, "rust_if_already_i128": 1},
            "scope": "one public scripted migration of existing apps, not a maintenance or blind study"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--cargo", default="cargo")
    parser.add_argument("--toolchain", default="1.87.0")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("this recipient test requires Linux")
    print(json.dumps(compare_migration(args.bvm.resolve(strict=True), args.cargo, args.toolchain), indent=2))
