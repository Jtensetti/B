"""Cross-check the Preview rule set and a chosen Node export on all pure test snippets.

Run as a module from the repository. This is supplementary to the default
edition, imported-module, web and historical release suites.
"""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

EDITION = "0.39-preview"
ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    result = subprocess.run(args, input=b"", capture_output=True, timeout=30)
    return result.returncode, result.stdout, result.stderr


def replay(reader, engine, target):
    # The same frozen reader, word selection and lowering as edition_worker.
    sys.path.insert(0, reader)
    from b_lang import compiler
    from b_lang.types import BError
    compiler.USE_NEW_WORDS = True
    if target == "js-exact":
        lowerer = runpy.run_path(str(ROOT / "b_lang/_preview_js_exact.py"))["ExactJS"]
    else:
        from b_lang.lowering_js import JavaScriptLowerer as lowerer

    cases = json.load(sys.stdin)
    counts = dict(total=len(cases), web=0, accepted=0, success=0, python_matches=0, matched_success=0)
    differences = []
    with tempfile.TemporaryDirectory() as tmp:
        bee, py, js = [Path(tmp) / ("sample." + ext) for ext in ("bee", "py", "cjs")]
        for source, location in cases.items():
            bee.write_text(source, encoding="utf-8")
            try:
                program = compiler.compile_b(source)
            except BError:
                program = None
            rc, _, err = run(engine, "check", bee, "--edition", EDITION)
            if program and any(s.op in {"style", "state", "action", "view"} for s in program.ir.statements):
                counts["web"] += 1
                if rc != 1 or b"requires the web target" not in err:
                    differences.append([location, "web diagnostic"])
                continue
            if (program is None and (rc != 1 or b"E_" not in err)) or (program and rc):
                differences.append([location, "acceptance", rc, err.decode(errors="replace")[:200]])
            if program is None:
                continue
            counts["accepted"] += 1
            py.write_text(program.source, encoding="utf-8")
            # Compare the installed export runtime separately. A broken import
            # must not count as a matching failure on empty stdin.
            program_runner = ("import sys,runpy; sys.path.insert(0,sys.argv[1]); "
                              "runpy.run_path(sys.argv[2], run_name='__main__')")
            reference = run(sys.executable, "-I", "-c", program_runner, reader, py)
            expected = reference[:2]
            exported = run(sys.executable, "-I", "-c", program_runner, ROOT, py)
            for label, result in (("reader", reference), ("Python", exported)):
                if result[0] and any(name in result[2] for name in
                                     (b"ImportError:", b"ModuleNotFoundError:", b"NameError:", b"SyntaxError:")):
                    differences.append([location, label, result[2].decode(errors="replace")[-300:]])
            if exported[:2] != expected:
                differences.append([location, "Python", repr(expected)[:200], repr(exported[:2])[:200]])
            else:
                counts["python_matches"] += 1
            counts["success"] += int(expected[0] == 0)
            native = run(engine, "run", bee, "--edition", EDITION)[:2]
            if native != expected:
                differences.append([location, "engine", repr(expected)[:200], repr(native)[:200]])
            try:
                js.write_text(lowerer().lower(program.optimized_ir), encoding="utf-8")
            except BError as error:
                differences.append([location, "export refused", str(error)])
                continue
            status, out, err = run("node", js)
            actual = status, out
            if actual != expected:
                differences.append([location, "Node", repr(expected)[:200], repr(actual)[:200],
                                    err.decode(errors="replace")[:300]])
            elif status == 0 and native == expected:
                counts["matched_success"] += 1
    print(json.dumps(dict(edition=EDITION, target=target, counts=counts, differences=differences,
                          cases_sha256=hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
                          engine_sha256=hashlib.sha256(Path(engine).read_bytes()).hexdigest()), indent=2))
    return int(bool(differences) or not counts["success"])


def main():
    from b_lang import editions, native
    from scripts.replay_native_source_cases import cases
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("js", "js-exact"), required=True)
    args = parser.parse_args()
    with editions.host_reader(EDITION) as root:
        worker = [sys.executable, "-I", Path(__file__).resolve(), "--reader", root,
                  Path(native.engine()).resolve(), args.target]
        return subprocess.run(worker, input=json.dumps(cases()).encode()).returncode


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--reader":
        raise SystemExit(replay(*sys.argv[2:]))
    raise SystemExit(main())
