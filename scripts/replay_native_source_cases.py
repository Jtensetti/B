"""Check acceptance and execution of standalone pure B literals found in the test suite."""
import ast
from contextlib import redirect_stdout
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from b_lang.compiler import compile_b
from b_lang.native import engine
from b_lang.types import BError

ROOT = Path(__file__).resolve().parents[1]
START = re.compile(r"^(?:fn|let|assert|print|record|enum|know|domain|unit|currency|permit|also|next|style|state|action|view)\s")
HOST = re.compile(r"^\s*(?:use|adopt|foreign)\b", re.MULTILINE)


def cases():
    found = {}
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                source = n.value.strip()
                if START.match(source) and not HOST.search(source):
                    found.setdefault(source, f"{path.name}:{n.lineno}")
    return found


def observed(compiled):
    previous = sys.stdin
    sys.stdin = io.StringIO()
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            exec(compiled.code, {"__name__": "__b_program__"})
    except (RuntimeError, ValueError, OSError, ArithmeticError, AssertionError, TypeError, KeyError):
        return 1, out.getvalue()
    finally:
        sys.stdin = previous
    return 0, out.getvalue()


def main():
    binary = engine()
    programs = cases()
    accepted = 0
    web_only = 0
    differences = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.bee"
        for source, location in programs.items():
            path.write_text(source, encoding="utf-8")
            try:
                compiled = compile_b(source)
            except BError:
                compiled = None
            built = subprocess.run([binary, "check", path], capture_output=True, text=True, timeout=30)
            if compiled and any(s.op in {"style", "state", "action", "view"} for s in compiled.ir.statements):
                if built.returncode != 0 and "E_BACKEND:" in built.stderr and "requires the web target" in built.stderr:
                    web_only += 1
                else:
                    differences.append((location, "web target diagnostic", source, built.stderr))
            elif (built.returncode == 0) != (compiled is not None):
                differences.append((location, "acceptance", source, built.stderr))
            elif compiled is not None:
                accepted += 1
                actual = subprocess.run([binary, "run", path], input="", capture_output=True, text=True, timeout=30)
                expected = observed(compiled)
                if (actual.returncode, actual.stdout) != expected:
                    differences.append((location, "execution", expected, actual.stdout, actual.stderr))
    print(f"{len(programs)} distinct snippets, {accepted} accepted and executed, "
          f"{web_only} require the web target, {len(differences)} differences")
    for difference in differences:
        print(difference, file=sys.stderr)
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
