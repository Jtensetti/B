"""List new typed Go functions and build each affected standard-library host offline."""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def canonical(line):
    # JSON's booleans, integers, floats and signed zeros are distinct here.
    return json.dumps(json.loads(line), sort_keys=True, allow_nan=False)


def probes():
    folder = Path(__file__).with_suffix("")
    reports = []
    for stem in ("numeric", "text", "system"):
        source = folder / (stem + ".bee")
        expected = source.with_suffix(".expected").read_text(encoding="utf-8").splitlines()
        program = source.read_text(encoding="utf-8")
        # These fixtures are straight-line programs. Count written call sites
        # separately from checking the complete resulting sequence of values.
        imports = dict((alias, name) for name, alias in
                       re.findall(r'^use go:"([^"]+)" as (\w+)$', program, re.M))
        calls = [imports[alias] + "." + member
                 for line in program.splitlines() if line.startswith(("let ", "print "))
                 for alias, member in re.findall(r'\b(\w+)\.(\w+)\(', line)]
        result = subprocess.run(
            [sys.executable, "-m", "b_lang.cli", "run", str(source), "--strict", "--edition", "0.39-preview"],
            cwd=ROOT, capture_output=True, timeout=600, env=dict(os.environ, BEE_CHECK_GO_RESULTS="Öresund"))
        actual = result.stdout.decode("utf-8").splitlines()
        ok = (result.returncode == 0 and not result.stderr and len(calls) == len(expected)
              and list(map(canonical, actual)) == list(map(canonical, expected)))
        report = dict(source=source.name, sites=calls, expected=len(expected), received=len(actual), matched=ok)
        if not ok:
            report.update(exit=result.returncode, stderr=result.stderr.decode("utf-8", "replace")[-800:], output=actual)
        reports.append(report)
        print(stem, len(calls), "matched" if ok else "failed", flush=True)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--probe", action="store_true", help="also run the Go 1.27 Unix Preview fixtures")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("choose a new report")
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="bee-go-audit-") as work:
        os.environ.update(GOWORK="off", GOPROXY="off", GOTOOLCHAIN="local",
                          B_CACHE_DIR=work, CGO_ENABLED="0")
        from b_lang import goadapter

        def go(*args):
            return subprocess.check_output(["go", *args], cwd=work, timeout=180, text=True).strip()

        packages = go("list", "std").splitlines()
        # The Go toolchain also ships private, vendored and unimportable packages.
        public = [name for name in packages if not {"internal", "vendor", "cmd"} & set(name.split("/"))
                  and name not in ("builtin", "unsafe")]
        rows = []
        for name in sorted(public):
            row = {"package": name}
            stage = "metadata"
            try:
                functions = goadapter.describe(name)
                ordinary = [f for f in functions.values() if "." not in f.name]
                extra = [f for f in ordinary if len(f.results) > 1]
                row.update(single=len(ordinary) - len(extra),
                           copy_forms=sum(bool(f.outputs) for f in functions.values()),
                           variadic=[f.name for f in ordinary if f.variadic],
                           nullable=[name for name in functions if name.startswith("nullable.")],
                           copy_only=[f.name for f in functions.values() if f.outputs and not f.results],
                           added=[dict(name=f.name, results=list(f.results), error=f.fails) for f in extra])
                if extra or row["copy_forms"] or row["nullable"] or row["variadic"]:
                    stage = "compile"
                    image = goadapter.host_for_snapshot(name)
                    row["host_sha256"] = sha256(image.read_bytes()).hexdigest()
                    print(name, len(extra), flush=True)
            except (goadapter.BError, ValueError, OSError, subprocess.SubprocessError) as exc:
                row["failed"] = stage
                row["diagnostic"] = str(exc).replace(work, "<work>")[:500]
                print("failed", name, stage, row["diagnostic"][:120], flush=True)
            rows.append(row)
        summary = dict(listed=len(packages), attempted=len(rows),
                       failed=sum("failed" in r for r in rows),
                       single_results=sum(r.get("single", 0) for r in rows),
                       variadic=sum(len(r.get("variadic", [])) for r in rows),
                       nullable_views=sum(len(r.get("nullable", [])) for r in rows),
                       copies=sum(r.get("copy_forms", 0) for r in rows),
                       previously_void=sum(len(r.get("copy_only", [])) for r in rows),
                       added=sum(len(r.get("added", [])) for r in rows),
                       hosts=sum("host_sha256" in r for r in rows))
        data = dict(go=go("version"), scope="go list std, public packages, CGO disabled",
                    excluded=sorted(set(packages) - set(public)), summary=summary, rows=rows)
        if args.probe:
            data["fixtures"] = reports = probes()
            known = {row["package"] + "." + f["name"] for row in rows for f in row.get("added", [])}
            sites = [site for report in reports for site in report["sites"]]
            summary.update(call_sites=len(sites), distinct_sites=len(set(sites)), missing=sorted(known - set(sites)),
                           unexpected=sorted(set(sites) - known), mismatched=sum(not r["matched"] for r in reports))
        with args.out.open("x", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
            file.write("\n")
        print(json.dumps(summary))
        return int(any(summary.get(name) for name in ("failed", "missing", "unexpected", "mismatched")))


if __name__ == "__main__":
    raise SystemExit(main())
