"""Cross-platform Hive release regression, independent of the historical study verdict."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile

# Share the established OS restrictions and the unrelated control executable.
# Do not invoke the registered study, generate its marker or write its artifacts.
TOOLS = Path(__file__).resolve().parents[1] / "experiments/permanence/offline-2"
LAUNCHER = runpy.run_path(str(TOOLS / "measure.py"))
SYSTEM = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}[platform.system()]
EXT = ".exe" if SYSTEM == "windows" else ""
ENGINE = "permanence-engine" + EXT
PRODUCT = "permanence-product" + EXT
CASES = [{"stdin": "125\n", "stdout": "259\n"},
         {"stdin": "-1\n", "stdout": "", "stderr": "E_CONTRACT: Precondition of valid failed\n"}]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build(engine, root, edition):
    def call(*args, denied=None):
        p = subprocess.run([engine, *args], cwd=root, capture_output=True, timeout=60)
        if denied:
            if p.returncode != 1 or p.stdout or denied not in p.stderr:
                raise RuntimeError(p)
        elif p.returncode or p.stderr:
            raise RuntimeError(p)

    guard = "fn valid(n: Int) -> Int pure requires n >= 0 = n\n"
    body = "fn rate(n: Int) -> Int pure = valid(n) * 2\n"
    for name, source in {"v1": guard + body, "v2": guard + body.replace(" * 2", " + n"),
                         "broken": body.replace("valid(n)", "n")}.items():
        (root / "lib.bee").write_text(source, encoding="utf-8")
        call("build", "lib.bee", "--edition", edition, "--target", "comb", "-o", name + ".comb")
    (root / "bill.bee").write_text("let n: Int = read_json(next_line())\nprint rates.rate(n) + 9\n")
    (root / "examples.json").write_text('{"rates.rate":[{"args":[125],"output":250}]}')
    call("build", "bill.bee", "--edition", edition, "--target", "hive", "--library", "rates=v1.comb",
         "--examples", "examples.json", "-o", "old.hive")
    old = (root / "old.hive").read_bytes()
    receipts = {name: digest((root / name).read_bytes())
                for name in ("v1.comb", "v2.comb", "broken.comb", "bill.bee", "examples.json")}
    for path in ("v1.comb", "bill.bee", "lib.bee", "examples.json"):
        (root / path).unlink()
    checks = json.dumps(CASES).encode()
    receipts["checks.json"] = digest(checks)
    (root / "checks.json").write_bytes(checks)
    for name, approved, error in (
        ("v2.comb", "v1.comb", b"replacement Comb SHA-256 mismatch"),
        ("broken.comb", "broken.comb", b"case 2: replacement"),
        ("v2.comb", "v2.comb", None),
    ):
        call("replace-hive-library", "--expect-sha256", digest(old), "old.hive", "--library", "rates=" + name,
             "--expect-library-sha256", "rates=" + receipts[approved],
             "--verify-stdio", digest(checks) + "=checks.json", "-o", "new.hive", denied=error)
        if (root / "old.hive").read_bytes() != old or (root / "new.hive").exists() != (error is None):
            raise RuntimeError("replacement publication mismatch")

    deliveries = {}
    for version in ("old", "new"):
        portable = (root / (version + ".hive")).read_bytes()
        call("pack", "--expect-sha256", digest(portable), version + ".hive", PRODUCT)
        program = root / PRODUCT
        checksum = digest(program.read_bytes())
        call("recover", PRODUCT, "-o", version + ".snapshot.hive",
             "--executable-snapshot", "--expect-sha256", checksum, "--new")
        program.unlink()
        deliveries[version] = (portable, (root / (version + ".snapshot.hive")).read_bytes(), checksum)
    if any(a == b for a, b in zip(deliveries["old"], deliveries["new"])):
        raise RuntimeError("approved replacement must change all three receipts")
    return deliveries, receipts


def isolated(image, args, work, stdin=""):
    if SYSTEM == "linux":
        unshare = shutil.which("unshare")
        start = (["sudo", "-n", unshare] if os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
                 else [unshare, "--user", "--map-root-user"])
        return LAUNCHER["invoke"](
            [*start, "--net", "--pid", "--fork", "--mount", f"--mount-proc={work / 'proc'}",
             shutil.which("env"), "-i", "PATH=", "HOME=/tmp", "TMPDIR=/tmp", shutil.which("chroot"),
             work, "/" + image, *args], work, stdin=stdin)
    return LAUNCHER["restricted"](image, args, work, SYSTEM, stdin)


def isolate(work, control, report):
    (work / "proc").mkdir()
    (work / "tmp").mkdir()
    for image in ENGINE, PRODUCT:
        shutil.copy2(control, work / image)
    # A local listener is unreachable from a new Linux network namespace.
    # Windows firewall policy needs an external target due to loopback exemptions.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        endpoint = "127.0.0.1:" + str(listener.getsockname()[1])
        if SYSTEM == "windows":
            if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
                raise RuntimeError("Windows firewall setup requires a disposable hosted runner")
            endpoint = socket.gethostbyname("github.com") + ":443"
        checks = {"connect": endpoint, "spawn": str(Path(sys.executable).resolve())}
        results = report["controls"] = {}
        for op, arg in checks.items():
            results["allow-" + op] = LAUNCHER["invoke"]([work / ENGINE, op, arg], work)["status"]
        if SYSTEM == "windows":
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-File", TOOLS / "firewall.ps1", "-Study", work], check=True, timeout=90)
            runpy.run_path(str(TOOLS / "windows_job.py"))["limit_driver_and_child"]()
        for image in ENGINE, PRODUCT:
            for op, arg in checks.items():
                results[image + "-" + op] = isolated(image, [op, arg], work)["status"]
            (work / image).unlink()
        if any(status != (0 if key.startswith("allow-") else 41) for key, status in results.items()):
            raise RuntimeError(f"isolation controls failed: {results}")


def restore(engine, work, delivery, other):
    portable, snapshot, checksum = delivery
    path = work / "app.hive"
    output = work / PRODUCT
    shutil.copy2(engine, work / ENGINE)
    refusals = replays = 0
    for data, wrong, command, suffix in (
        (portable, other[0], ["run"], path.name),
        (snapshot, other[1], ["export-native", path.name, "-o", PRODUCT], "--new"),
    ):
        path.write_bytes(data)
        args = [*command, "--expect-sha256"]
        result = isolated(ENGINE, [*args, digest(wrong), suffix], work, "125\n")
        if (result["status"] != 1 or result["stdout"] or "SHA-256 mismatch" not in result["stderr"]
                or output.exists()):
            raise RuntimeError(f"incorrect receipt accepted or output created: {result}")
        refusals += 1
        args += [digest(data), suffix]
        image = ENGINE
        if command[0] == "export-native":
            result = isolated(ENGINE, args, work)
            # A timeout may leave a fully published file and a status of None.
            if (result != {"status": 0, "stdout": "", "stderr": ""}
                    or digest(output.read_bytes()) != checksum):
                raise RuntimeError(f"snapshot restoration failed: {result}")
            (work / ENGINE).unlink()
            image, args = PRODUCT, []
            if path.read_bytes() != snapshot:
                raise RuntimeError("snapshot changed during verification")
            path.unlink()
        for case in CASES:
            result = isolated(image, args, work, case["stdin"])
            expected = {"status": int("stderr" in case), "stdout": case["stdout"], "stderr": case.get("stderr", "")}
            if result != expected:
                raise RuntimeError(f"{image}: {result} differs from {expected}")
            replays += 1
        if image == ENGINE and path.read_bytes() != portable:
            raise RuntimeError("portable Hive changed during execution")
    output.unlink()
    return {"portable": digest(portable), "snapshot": digest(snapshot), "executable": checksum,
            "refusals": refusals, "replays": replays}


def publish(engine, edition, deliveries, checks_sha, engine_sha):
    # The original build directory has gone away. Publication needs to run
    # both programs, so finish it before the recipient's Windows job limit.
    old, new = deliveries["old"][0], deliveries["new"][0]
    with tempfile.TemporaryDirectory() as stage:
        root = Path(stage)
        (root / "old.hive").write_bytes(old)
        (root / "candidate.hive").write_bytes(new)
        (root / "cases.json").write_bytes(json.dumps(CASES).encode())
        result = subprocess.run([engine, "check-hive-stdio", digest(old) + "=old.hive",
                                 digest(new) + "=candidate.hive", checks_sha + "=cases.json",
                                 "--publish", "released.hive"], cwd=root, capture_output=True, timeout=60)
        if (result.returncode or result.stderr or (root / "released.hive").read_bytes() != new
                or (root / "old.hive").read_bytes() != old):
            raise RuntimeError(f"source-free publication failed: {result}")
    if json.loads(result.stdout) != {
        "format": "bee-hive-publication-v1", "engine_sha256": engine_sha, "baseline_sha256": digest(old),
        "hive_sha256": digest(new), "cases_file_sha256": checks_sha, "case_count": len(CASES),
        "edition": edition, "target": "any/any", "standalone": False,
    }:
        raise RuntimeError("unexpected publication receipt")
    return result.stdout


def replay_publication(engine, work, deliveries, receipt):
    # Keep one archive at a time. Neither checks.json nor a toolchain is
    # needed to verify the receipt and run either choice from it.
    shutil.copy2(engine, work / ENGINE)
    proof, path = work / "receipt.json", work / "app.hive"
    proof.write_bytes(receipt)
    pin = digest(receipt) + "=receipt.json"
    refusals = replays = 0
    for version in ("old", "new", "old"):
        archive = deliveries[version][0]
        path.write_bytes(archive)
        role = ["--baseline"] if version == "old" else []
        other = [] if role else ["--baseline"]
        for key, selection in ((pin, other), ("0" * 64 + "=receipt.json", role)):
            denied = isolated(ENGINE, ["run", "--publication", key, *selection, path.name], work, "125\n")
            if denied["status"] != 1 or denied["stdout"] or "SHA-256 mismatch" not in denied["stderr"]:
                raise RuntimeError(f"wrong release or receipt was not rejected: {denied}")
            refusals += 1
        for case in CASES:
            result = isolated(ENGINE, ["run", "--publication", pin, *role, path.name], work, case["stdin"])
            expected = {"status": int("stderr" in case), "stdout": case["stdout"], "stderr": case.get("stderr", "")}
            if result != expected:
                raise RuntimeError(f"{version} publication: {result} differs from {expected}")
            replays += 1
        if proof.read_bytes() != receipt or path.read_bytes() != archive:
            raise RuntimeError("publication receipt or Hive changed during replay")
    for item in (path, proof, work / ENGINE):
        item.unlink()
    return {"receipt_sha256": digest(receipt), "receipt": json.loads(receipt),
            "replays": replays, "refusals": refusals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    engine = args.engine.resolve(strict=True)
    if args.platform not in {SYSTEM + "-amd64", SYSTEM + "-arm64"}:
        raise RuntimeError(f"unrecognized target {args.platform}")
    target = args.platform.removeprefix(SYSTEM + "-")
    host = "darwin" if SYSTEM == "macos" else SYSTEM
    for binary in engine, args.control:
        metadata = {s.strip() for s in subprocess.check_output(["go", "version", "-m", binary], text=True).splitlines()}
        if not {"build\tGOOS=" + host, "build\tGOARCH=" + target, "build\tCGO_ENABLED=0"} <= metadata:
            raise RuntimeError(f"wrong target or CGO for {binary}")
    report = {"platform": args.platform, "commit": os.getenv("GITHUB_SHA"), "engine": digest(engine.read_bytes()),
              "passed": False, "steps": []}
    try:
        archives = {}
        report["inputs"] = {}
        for edition in ("0.38", "0.39-preview"):
            with tempfile.TemporaryDirectory() as source:
                archives[edition], report["inputs"][edition] = build(engine, Path(source), edition)
        proofs = {edition: publish(engine, edition, pair, report["inputs"][edition]["checks.json"], report["engine"])
                  for edition, pair in archives.items()}
        with tempfile.TemporaryDirectory() as recipient:
            work = Path(recipient).resolve()
            isolate(work, args.control, report)
            for edition, deliveries in archives.items():
                for version, other in (("old", "new"), ("new", "old"), ("old", "new")):
                    record = restore(engine, work, deliveries[version], deliveries[other])
                    report["steps"].append({"edition": edition, "version": version, **record})
            report["publications"] = {}
            for edition, pair in archives.items():
                report["publications"][edition] = replay_publication(engine, work, pair, proofs[edition])
        report["passed"] = True
    finally:
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
