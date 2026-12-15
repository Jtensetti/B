"""Rebuild QH programs at two paths and replay after deleting each source tree."""
import argparse
import ast
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from measure import archive, digest

QH = "7a34574ae4cfe31235f698ad9c0f631154ef9d49"
# Linux amd64 standalone executables downloaded from the two native CI jobs.
RECEIPTS = {
    "628d879f": "48765c880c2352843ba2077bb51cccb0841b8ec39132ea78afefc1300a21539d",
    "c8e67d3c": "f69e2356371610542adbd08d9d1e8608fa5017c6a5825e8f41ff38e647975a5c",
}
# Captured independently from the native QH programs before running this probe.
EXPECTED = {
    "commands": "57086403888fb56d6c79fffab0f96c1b03cb0963d7f76aee5d2f1fd717c8ef71",
    "page": "aa4cebb189f66e12c71077e8b699c9a8a9b212bd5cb1d2162b184419e20dfe95",
}


def fixtures(browser, temp):
    archive(browser, QH, temp, "host", "tests/test_responsive_media.py")
    tree = ast.parse((temp / "tests/test_responsive_media.py").read_text())
    card = next(ast.literal_eval(n.value) for n in tree.body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "CARD")
    sys.path.insert(0, str(temp / "host"))
    from document import Document
    doc = Document("https://example.test/")
    doc.feed(card * 150)
    page = json.dumps(doc.finish(width=1024)).encode()
    if digest(page) != "918e9713e06b47890597c4dc569d9fc44d46dfc884e133f1c71c92a4a6764414":
        raise ValueError("unexpected page")
    return {"commands": b'{"query":":","tabs":[]}', "page": page}


def run(browser, binaries, output, root):
    inputs = fixtures(browser, root / "models")
    for rev, exe in binaries.items():
        if digest(exe.read_bytes()) != RECEIPTS[rev]:
            raise ValueError(f"unverified {rev} executable")
    for rev, compiler in binaries.items():
        for label in ["short", "a longer path with spaces"]:
            source = root / rev / label
            archive(browser, QH, source, "engine")
            builds = {}
            for name in inputs:
                target = source.with_name(label + "-" + name + ".hive")
                built = subprocess.run([compiler, "build", f"engine/{name}.bee", "--target", "hive",
                                        "--edition", "0.38", "-o", target], cwd=source, capture_output=True,
                                       timeout=30, env={"PATH": "", "HOME": str(source)})
                row = dict(compiler=rev, location=label, name=name, build_exit=built.returncode, runs=[])
                output.append(row)
                if built.returncode:
                    row["error"] = built.stderr.decode(errors="replace")[:200]
                    continue
                row["archive"] = digest(target.read_bytes())
                row["size"] = target.stat().st_size
                builds[name] = (target, row)
            shutil.rmtree(source)
            for name, (target, row) in builds.items():
                for runner, exe in binaries.items():
                    with tempfile.TemporaryDirectory(dir=root) as recipient:
                        receipt = row["archive"]
                        args = dict(cwd=recipient, env={"PATH": "", "HOME": recipient},
                                    capture_output=True, timeout=30)
                        verify = subprocess.run([exe, "verify", "--no-declared-externals", target], **args)
                        process = subprocess.run([exe, "run", "--expect-sha256", receipt, target],
                                                 input=inputs[name], **args)
                        ok = (verify.returncode == process.returncode == 0 and not process.stderr
                              and digest(process.stdout) == EXPECTED[name])
                        row["runs"].append(dict(runner=runner, verify_exit=verify.returncode,
                                                exit=process.returncode, output=digest(process.stdout),
                                                stderr=process.stderr.decode(errors="replace")[:200], valid=ok))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("browser", "pin", "candidate", "output"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    rows = []
    report = dict(qh=QH, executables=RECEIPTS, expected=EXPECTED, builds=rows, passed=False)
    with args.output.open("x") as out, tempfile.TemporaryDirectory() as work:
        try:
            run(args.browser.resolve(), dict(zip(RECEIPTS, [args.pin.resolve(), args.candidate.resolve()])),
                rows, Path(work))
            report["passed"] = (len(rows) == 8 and
                                all(len(r["runs"]) == 2 and all(t["valid"] for t in r["runs"]) for r in rows)
                                and all(len({r["archive"] for r in rows if r["name"] == name}) == 1
                                        for name in EXPECTED))
        finally:
            json.dump(report, out, indent=2)
            out.write("\n")
    sys.exit(0 if report["passed"] else 1)
