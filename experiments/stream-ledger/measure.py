"""Run PLAN.md's Linux invoice comparisons and journal probe once per revision.

Run from a clean checkout after prefetching locked Cargo dependencies.
Use --checkout /path/to/old/worktree to measure an earlier revision with
these probes. Source, race, historical replay and CI checks are separate.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STUDY = Path("experiments/bee-rust-replacement")
ARMS = ("bee", "rust", "bee_summary")
TIME, RSS = "completion_ms", "peak_process_rss_kib"
PAIRS = 7
PRIMARY = 1_000_000


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def git(repo, *args):
    return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=repo,
                                   stderr=subprocess.STDOUT, text=True).strip()


def snapshot(checkout):
    # A Git worktree may have a .git file and a detached HEAD.
    for repo, paths in [(checkout, ["."]), (ROOT, [HERE.relative_to(ROOT), STUDY / "meter.c"])]:
        if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
            raise ValueError(f"expected a checkout root at {repo}")
        changes = git(repo, "status", "--porcelain", "--untracked-files=all", "--", *paths)
        if changes:
            raise ValueError(f"uncommitted measurement inputs in {repo}\n{changes}")
    manifest = HERE / "frozen.sha256"
    files = {}
    for line in manifest.read_text(encoding="ascii").splitlines():
        expected, name = line.split("  ", 1)
        if name in files or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError(f"invalid frozen path {name!r}")
        files[name] = sha(checkout / STUDY / name)
        if files[name] != expected:
            raise ValueError(f"frozen SHA-256 mismatch for {name}: {files[name]} != {expected}")
    if not {"compare.py", "meter.c", "rollup.bee", "rollup-summary.bee", "baseline/Cargo.toml",
            "baseline/Cargo.lock", "baseline/src/main.rs"} <= files.keys():
        raise ValueError("incomplete frozen.sha256")
    if sha(ROOT / STUDY / "meter.c") != files["meter.c"]:
        raise ValueError("journal meter differs from the frozen meter")
    probes = {name: sha(HERE / name) for name in
              ("PLAN.md", "frozen.sha256", "measure.py", "pipe_check.py", "journal.bee")}
    return dict(revision=git(checkout, "rev-parse", "HEAD"), probes_revision=git(ROOT, "rev-parse", "HEAD"),
                frozen_sha256=files, probes_sha256=probes)


def invoice_gates(raw, size, binaries):
    """Check completeness for both series. Only the registered primary has performance gates."""
    samples = raw["samples"]
    if len(samples) != PAIRS or any(sorted(pair["order"]) != sorted(ARMS) for pair in samples):
        raise ValueError("expected seven complete shuffled triples")
    for pair in samples:
        for arm in ARMS:
            ms, rss = pair[arm][TIME], pair[arm][RSS]
            if type(ms) not in (int, float) or not math.isfinite(ms) or ms < 0 or type(rss) is not int or rss < 0:
                raise ValueError(f"invalid {arm} observation {pair[arm]}")
    medians = {arm: {k: statistics.median(pair[arm][k] for pair in samples)
                     for k in (TIME, RSS)} for arm in ARMS}
    gates = {
        "registered_rows": raw["rows"] == size,
        "acceptance_11": raw["distinct_acceptance_cases"] == 11,
        "seven_triples": True,
        "executable_sizes": raw["bytes"] == {arm: path.stat().st_size for arm, path in binaries.items()},
        "medians_match_samples": raw["medians"] == medians,
    }
    if size == PRIMARY:
        primary, rust = medians["bee_summary"], medians["rust"]
        gates["median_completion_strictly_below_rust"] = primary[TIME] < rust[TIME]
        gates["median_rss_strictly_below_rust"] = primary[RSS] < rust[RSS]
        for i, pair in enumerate(samples, 1):
            gates[f"trial_{i}_completion_below_500_ms"] = pair["bee_summary"][TIME] < 500
            gates[f"trial_{i}_rss_at_most_32768_kib"] = 0 < pair["bee_summary"][RSS] <= 32_768
    return dict(input_sha256=raw["input_sha256"], medians=medians, gates=gates)


def journal_gates(raw, engine):
    attempts = raw["attempts"]
    expected = [("reconcile", "native", 10_000_000), ("syntax", "native", PRIMARY),
                ("type", "native", PRIMARY), ("difference", "native", PRIMARY),
                ("row_limit", "native", 10_000_001), ("replay", "hive", 10_000_000)]
    return dict(gates={
        "journal": raw["passed"] is True,
        "delivery_engine": raw["delivery_sha256"]["bvm"] == sha(engine),
        "edition": raw["edition"] == "0.39-preview",
        "registered_attempts": [(a["name"], a["target"], a["valid_prefix"]) for a in attempts] == expected,
        "same_input": raw["same_replay_input"] is True,
        "all_attempts_passed": all(a["passed"] is True for a in attempts),
        "all_peak_rss_at_most_32768_kib": all(0 < a.get(RSS, 0) <= 32_768 for a in attempts),
    })


def now():
    return datetime.now(timezone.utc).isoformat()


class Series:
    def __init__(self, out, checkout, cpu):
        self.out, self.checkout = out, checkout
        self.env = dict(os.environ, CGO_ENABLED="0", GOTOOLCHAIN="local", GOWORK="off", GOFLAGS="",
                        GIT_OPTIONAL_LOCKS="0", PYTHONDONTWRITEBYTECODE="1")
        self.report = dict(started=now(), passed=False, scope="invoice and journal only",
                           platform=platform.platform(), cpu=cpu, checkout=str(checkout), probes=str(ROOT),
                           python=sys.version, commands=[], checks={}, errors=[])

    def save(self):
        tmp = self.out / "report.tmp"
        tmp.write_text(json.dumps(self.report, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.out / "report.json")

    def fail(self, stage, error):
        message = f"{stage}: {error}"
        self.report["errors"].append(message)
        print(message, file=sys.stderr, flush=True)

    def run(self, name, args, cwd, stdout=None):
        output = stdout or name + ".stdout"
        row = dict(name=name, argv=list(map(str, args)), cwd=str(cwd), started=now(),
                   stdout=output, stderr=name + ".stderr", exit=None)
        self.report["commands"].append(row)
        self.save()
        print(name, flush=True)
        try:
            with (self.out / output).open("xb") as out, (self.out / row["stderr"]).open("xb") as err:
                proc = subprocess.run(row["argv"], cwd=cwd, env=self.env, stdout=out, stderr=err)
            row["exit"] = proc.returncode
            if proc.returncode:
                self.fail(name, f"exit {proc.returncode}, see {row['stderr']}")
        except OSError as exc:
            self.fail(name, exc)
        row["finished"] = now()
        self.save()
        return row["exit"] == 0

    def assess(self, name, check, *args):
        try:
            raw = json.loads((self.out / f"{name}.json").read_bytes())
            result = check(raw, *args)
            self.report["checks"][name] = result
            failed = [key for key, passed in result["gates"].items() if not passed]
            if failed:
                self.fail(name, ", ".join(failed))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            self.fail(name, f"missing or invalid observations: {exc}")
        self.save()

    def measure(self, scratch):
        repo = self.checkout
        study = repo / STUDY
        vm = repo / "b_lang/nativevm"
        self.env["TMPDIR"] = str(scratch)
        self.report["before"] = snapshot(repo)
        self.report["affinity_before"] = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {self.report["cpu"]})
        self.report["affinity"] = sorted(os.sched_getaffinity(0))
        for tool, args in [("go", ["version"]), ("rustc", ["-Vv"]), ("cargo", ["-Vv"]), ("cc", ["--version"])]:
            self.run(tool, [tool, *args], vm if tool == "go" else repo)
        if (self.out / "go.stdout").read_text().strip() != "go version go1.24.11 linux/amd64":
            raise ValueError("PLAN.md requires Go 1.24.11 on Linux amd64")
        dest = self.out / "bin"
        dest.mkdir()
        engine = dest / "bvm"
        binaries = {name: dest / name for name in ARMS}
        built = self.run("build-engine", ["go", "build", "-mod=vendor", "-trimpath",
                                         "-buildvcs=false", "-o", engine, "."], vm)
        ready = built
        if built:
            for arm, source in [("bee", "rollup.bee"), ("bee_summary", "rollup-summary.bee")]:
                ok = self.run("build-" + arm, [engine, "build", study / source, "--edition", "0.38",
                                              "--target", "native", "-o", binaries[arm]], repo)
                ready = ready and ok
        target = scratch / "cargo"
        rust = self.run("build-rust", ["cargo", "build", "--manifest-path", study / "baseline/Cargo.toml",
                                       "--release", "--locked", "--offline", "--target-dir", target], repo)
        if rust:
            try:
                shutil.copy2(target / "release/invoice-rollup-reference", binaries["rust"])
            except OSError as exc:
                self.fail("stage-rust", exc)
                rust = False
        self.report["binary_sha256"] = {p.name: sha(p) for p in dest.iterdir() if p.is_file()}
        python = [sys.executable, "-I", "-B"]  # Keep compare.py assertions enabled even with PYTHONOPTIMIZE.
        for size in (25_000, PRIMARY):
            name = f"invoice-{size}"
            if not (ready and rust):
                self.fail(name, "cannot compare without all three executables")
                continue
            self.run(name, [*python, study / "compare.py", binaries["bee"], binaries["rust"],
                            "--bee-summary", binaries["bee_summary"], "--rows", size, "--pairs", PAIRS],
                     repo, name + ".json")
            self.assess(name, invoice_gates, size, binaries)
        if built:
            self.run("pipe", [*python, HERE / "pipe_check.py", "--engine", engine,
                              "--out", self.out / "pipe.json"], ROOT)
            self.assess("pipe", journal_gates, engine)
        else:
            self.fail("pipe", "engine build failed")
        after = self.report["after"] = snapshot(repo)
        for key in ("revision", "frozen_sha256", "probes_sha256"):
            if after[key] != self.report["before"][key]:
                self.fail(key, "changed during the series")
        if self.report["binary_sha256"] != {p.name: sha(p) for p in dest.iterdir() if p.is_file()}:
            self.fail("binaries", "changed during the series")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT, help="clean Git worktree to compile")
    parser.add_argument("--cpu", type=int, choices=[8], default=8, help="registered CPU (8)")
    parser.add_argument("--out", type=Path, required=True, help="new directory outside both worktrees")
    args = parser.parse_args()
    checkout, out = args.checkout.resolve(), args.out.resolve()
    if sys.platform != "linux" or platform.machine() != "x86_64":
        parser.error("PLAN.md requires Linux x86-64")
    if out.is_relative_to(checkout) or out.is_relative_to(ROOT):
        parser.error("write observations outside both worktrees")
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    series = Series(out, checkout, args.cpu)
    try:
        with tempfile.TemporaryDirectory(dir=out, prefix="work-") as scratch:
            series.measure(Path(scratch))
    except subprocess.CalledProcessError as exc:
        series.fail("git", exc.output or exc)
    except (OSError, ValueError) as exc:
        series.fail("environment", exc)
    series.report.update(finished=now(), passed=not series.report["errors"])
    series.save()
    files = sorted(path for path in out.rglob("*") if path.is_file())
    with (out / "SHA256SUMS").open("x", encoding="utf-8") as sums:
        for path in files:
            print(sha(path), " ", path.relative_to(out), sep="", file=sums)
    return 0 if series.report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
