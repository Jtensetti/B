"""Run the original pure example programs with their historical host and today's B engine."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def worker(package, edition, vm):
    sys.path.insert(0, package)
    from b_lang.compiler import compile_b
    from b_lang.types import BError
    spec = importlib.util.spec_from_file_location('early_bir', ROOT / 'b_lang' / 'edition_worker.py')
    early = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(early)
    files = json.load(sys.stdin)
    results = {'executed': 0, 'fragments': 0, 'mismatches': []}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'test.bir'
        for filename, source in files.items():
            # Ignore foreign examples and declarations before invoking any host adapters.
            if re.search(r'^\s*(?:use|foreign|adopt)\b', source, re.MULTILINE):
                continue
            try:
                compiled = compile_b(source)
            except BError:
                # Some .bee files are edit fragments consumed with a base program.
                results['fragments'] += 1
                continue
            artifact = compiled.ir.to_dict() if hasattr(compiled, 'ir') else early.early_ir(compiled)
            if artifact.get('foreign_symbols') or any(s['op'] == 'import' for s in artifact['statements']):
                continue
            artifact.update(language_edition=edition, execution_rules=2 if edition == '0.1' else 1)
            path.write_text(json.dumps(artifact), encoding='utf-8')
            output = io.StringIO()
            previous = sys.stdin
            sys.stdin = io.StringIO('')
            status = 0
            try:
                with contextlib.redirect_stdout(output):
                    exec(compiled.code, {'__name__': '__b_program__'})
            except (RuntimeError, ValueError, OSError, AssertionError, ArithmeticError):
                status = 1
            finally:
                sys.stdin = previous
            source_file = Path(tmp) / 'program.bee'
            source_file.write_text(source, encoding='utf-8')
            for mode, command in (('BIR', [vm, str(path)]),
                                  ('source', [vm, 'run', str(source_file), '--edition', edition])):
                actual = subprocess.run(command, input='', capture_output=True, text=True, timeout=30)
                if (actual.returncode, actual.stdout) != (status, output.getvalue()):
                    results['mismatches'].append({'file': filename, 'mode': mode,
                                                  'expected': [status, output.getvalue()],
                                                  'actual': [actual.returncode, actual.stdout, actual.stderr]})
            results['executed'] += 1
    print(json.dumps(results))


def main():
    from b_lang import editions, native
    total = 0
    errors = []
    vm = native.engine()
    for edition, entry in editions.catalog().items():
        commit = entry['commit']
        paths = subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', commit, 'examples'],
                                        cwd=ROOT, text=True).splitlines()
        files = {p: subprocess.check_output(['git', 'show', f'{commit}:{p}'], cwd=ROOT).decode('utf-8')
                 for p in paths if Path(p).suffix in ('.b', '.bee', '.b4', '.bsrc')}
        with editions.reader(edition) as reader:
            report = subprocess.run([sys.executable, '-I', __file__, '--worker', str(reader), edition, vm],
                                    input=json.dumps(files), text=True, stdout=subprocess.PIPE, check=True)
        data = json.loads(report.stdout)
        if not data['executed']:
            errors.append((edition, 'No pure historical program executed'))
        errors.extend((edition, mismatch) for mismatch in data['mismatches'])
        print(f"B {edition}: {data['executed']} historical programs, {len(data['mismatches'])} differences", flush=True)
        total += data['executed']
    print(f'{total} historical program/edition combinations, {len(errors)} differences')
    if errors:
        raise SystemExit(json.dumps(errors, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    if sys.argv[1:2] == ['--worker']:
        worker(*sys.argv[2:])
    else:
        main()
