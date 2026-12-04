"""Capture the original readers' examples and replay the same cases with a standalone bvm."""
import argparse
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'b_lang/editions/catalog.json'


def worker(package, edition):
    sys.path.insert(0, package)
    from b_lang import compiler
    if edition in {"0.38", "0.39-preview"}:
        compiler.USE_NEW_WORDS = True
    compile_b = compiler.compile_b
    from b_lang.types import BError
    spec = importlib.util.spec_from_file_location('early_bir', ROOT / 'b_lang/edition_worker.py')
    early = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(early)
    cases = []
    for name, source in json.load(sys.stdin).items():
        if re.search(r'^\s*(?:use|foreign|adopt)\b', source, re.MULTILINE):
            continue
        try:
            compiled = compile_b(source)
        except BError:
            # Some example files are edit fragments rather than standalone programs.
            continue
        artifact = compiled.ir.to_dict() if hasattr(compiled, 'ir') else early.early_ir(compiled)
        if artifact.get('foreign_symbols') or any(s['op'] == 'import' for s in artifact['statements']):
            continue
        artifact.update(language_edition=edition, execution_rules=2 if edition == '0.1' else 1)
        if any(s['op'] in {'style', 'state', 'action', 'view'} for s in artifact['statements']):
            cases.append(dict(name=name, source=source, bir=artifact, target='web'))
            continue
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
        cases.append(dict(name=name, source=source, bir=artifact, status=status, stdout=output.getvalue()))
    print(json.dumps(cases))


def collect():
    from b_lang import editions
    groups = {}
    for edition, entry in editions.catalog().items():
        commit = entry['commit']
        examples = 'examples/bee038' if edition in {"0.38", "0.39-preview"} else 'examples'
        paths = subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', commit, examples],
                                        cwd=ROOT, text=True).splitlines()
        files = {p: subprocess.check_output(['git', 'show', f'{commit}:{p}'], cwd=ROOT).decode('utf-8')
                 for p in paths if Path(p).suffix in ('.b', '.bee', '.b4', '.bsrc')}
        with editions.reader(edition) as reader:
            raw = subprocess.check_output([sys.executable, '-I', __file__, '--worker', str(reader), edition],
                                          input=json.dumps(files).encode('ascii'))
        groups[edition] = json.loads(raw)
        if not groups[edition]:
            raise ValueError(f'No pure historical program for B {edition}')
    return groups


def replay(groups, vm, summary=None):
    if groups.keys() != json.loads(CATALOG.read_bytes()).keys():
        raise ValueError('Replay corpus does not cover the frozen edition catalog')
    vm = str(Path(vm).resolve(strict=True))
    errors = []
    web_only = 0
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        # Only the test driver needs Python. The engine gets no toolchain on PATH.
        env = {**os.environ, 'PATH': str(work / 'no-hosts'), 'PYTHONPATH': '', 'PYTHONHOME': '', 'BVM': ''}

        def run(*args):
            return subprocess.run([vm, *args], input=b'', capture_output=True, timeout=30, cwd=work, env=env)

        archived, rebuilt = work / 'archive.bir', work / 'rebuilt.bir'
        for edition, cases in groups.items():
            if not cases:
                raise ValueError(f'No cases for B {edition}')
            for case in cases:
                name = case['name']
                source = work / Path(name).name
                source.write_bytes(case['source'].encode('utf-8'))
                archived.write_bytes(json.dumps(case['bir']).encode('ascii'))
                built = run('build', source, '--edition', edition, '--target', 'bir', '-o', rebuilt)
                if case.get('target') == 'web':
                    for mode, result in [('source', built), ('historical BIR', run(archived))]:
                        if not (result.returncode and b'E_BACKEND:' in result.stderr
                                and b'requires the web target' in result.stderr):
                            errors.append((edition, name, mode, 'expected web-target diagnostic',
                                           result.returncode, result.stderr.decode('utf-8', errors='replace')))
                    web_only += 1
                    continue
                artifacts = [('historical BIR', archived)]
                if built.returncode:
                    errors.append((edition, name, 'build', built.stderr.decode('utf-8', errors='replace')))
                else:
                    artifacts.append(('rebuilt source', rebuilt))
                for mode, artifact in artifacts:
                    actual = run(artifact)
                    if (actual.returncode, actual.stdout) != (case['status'], case['stdout'].encode('utf-8')):
                        errors.append((edition, name, mode, 'expected', case['status'], case['stdout'],
                                       'actual', actual.returncode, actual.stdout.decode('utf-8', errors='replace'),
                                       actual.stderr.decode('utf-8', errors='replace')))
                rebuilt.unlink(missing_ok=True)
            print(f'B {edition}: {len(cases)} historical programs', flush=True)
    combinations = sum(len(cases) for cases in groups.values())
    print(f'{combinations - web_only} historical program/edition combinations executed, '
          f'{web_only} require the web target, {len(errors)} differences')
    if summary is not None:
        summary.write_text(json.dumps({'editions': len(groups), 'cases': combinations,
                                       'executed': combinations - web_only, 'web_only': web_only,
                                       'differences': len(errors)}) + '\n', encoding='utf-8')
    if errors:
        raise SystemExit(json.dumps(errors, ensure_ascii=True, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--export', type=Path, help='write expected outputs, original sources and historical BIR')
    mode.add_argument('--replay', type=Path, help='use a previously exported corpus without executing reference code')
    parser.add_argument('--engine', type=Path, help='standalone executable for this OS and CPU')
    parser.add_argument('--summary', type=Path, help='write case, edition and difference counts as JSON')
    args = parser.parse_args()
    groups = json.loads(args.replay.read_bytes()) if args.replay else collect()
    if args.export:
        args.export.write_bytes(json.dumps(groups, separators=(',', ':')).encode('ascii'))
        print(f'Exported {sum(map(len, groups.values()))} programs across {len(groups)} editions')
        return
    if args.engine is None:
        from b_lang.native import engine
        args.engine = engine()
    replay(groups, args.engine, args.summary)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--worker']:
        worker(*sys.argv[2:])
    else:
        main()
