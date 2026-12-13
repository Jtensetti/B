"""Private build-time worker. Imports the selected frozen reader in a fresh interpreter."""
import ast
from contextlib import nullcontext
import inspect
import json
import os
from pathlib import Path
import runpy
import sys


OPS = {ast.Add: 'add', ast.Sub: 'sub', ast.Mult: 'mul', ast.Div: 'div', ast.Mod: 'mod',
       ast.Lt: '<', ast.Gt: '>', ast.LtE: '<=', ast.GtE: '>=', ast.Eq: '==', ast.NotEq: '!='}


def node(op, *operands, **attributes):
    return {'op': op, **({'operands': operands} if operands else {}), **attributes}


def expression(n):
    if isinstance(n, ast.Constant):
        return node('literal', value=n.value)
    if isinstance(n, ast.Name):
        return node('name', value=n.id)
    if isinstance(n, ast.UnaryOp):
        return node('not' if isinstance(n.op, ast.Not) else 'neg', expression(n.operand))
    if isinstance(n, ast.BinOp):
        return node(OPS[type(n.op)], expression(n.left), expression(n.right))
    if isinstance(n, ast.BoolOp):
        op = 'and' if isinstance(n.op, ast.And) else 'or'
        result = expression(n.values[0])
        for right in n.values[1:]:
            result = node(op, result, expression(right))
        return result
    if isinstance(n, ast.Compare):
        return node('cmp', expression(n.left), expression(n.comparators[0]), value=OPS[type(n.ops[0])])
    if isinstance(n, ast.IfExp):
        # The original compiler implements ?? with a single temporary and an is-not-None test.
        if isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.NamedExpr):
            return node('coalesce', expression(n.test.left.value), expression(n.orelse))
        return node('conditional', expression(n.test), expression(n.body), expression(n.orelse))
    if isinstance(n, ast.List):
        return node('list', *map(expression, n.elts))
    if isinstance(n, ast.Dict):
        return node('dict', *(expression(x) for items in zip(n.keys, n.values) for x in items))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
        if n.func.id == '_b_guard':
            return node('guard', expression(n.args[0]), type=n.args[1].value)
        if n.func.id.startswith('_b_'):
            raise ValueError('E_FOREIGN: this program uses a foreign host')
        return node('call', expression(n.func), *map(expression, n.args))
    raise ValueError(f'E_BIR: unsupported early B expression {type(n).__name__}')


def early_ir(compiled):
    # B 0.1–0.4 predate BIR. Translate ONLY the closed set of AST shapes emitted
    # by those checked compilers. Python source supplied by a caller is never interpreted.
    statements = []
    for s in ast.parse(compiled.source).body:
        if isinstance(s, ast.ImportFrom) and s.module == 'b_lang.runtime':
            continue
        if isinstance(s, ast.Assign):
            item = {'op': 'let', 'name': s.targets[0].id, 'expression': expression(s.value)}
        elif isinstance(s, ast.FunctionDef):
            if len(s.body) != 1 or not isinstance(s.body[0], ast.Return):
                raise ValueError('E_BIR: unexpected early B function body')
            item = {'op': 'fn', 'name': s.name, 'parameters': [{'name': a.arg, 'type': 'Any'} for a in s.args.args],
                    'expression': expression(s.body[0].value)}
        elif isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and isinstance(s.value.func, ast.Name) and s.value.func.id == 'print':
            item = {'op': 'print', 'expression': expression(s.value.args[0])}
        elif isinstance(s, ast.If) and isinstance(s.test, ast.UnaryOp) and isinstance(s.test.op, ast.Not):
            item = {'op': 'assert', 'expression': expression(s.test.operand)}
        elif isinstance(s, ast.Pass):
            continue
        else:
            raise ValueError(f'E_BIR: unsupported early B statement {type(s).__name__}')
        statements.append(item)
    return {'schema': 'bir', 'version': 1, 'statements': statements, 'foreign_symbols': []}


def mark_preview_comb(artifact):
    # The reference evaluator treats _ as a discard. Use a private positional
    # name in new Comb so the native engine cannot shadow an outer _.
    preview_words = {"to_float": "to_float_preview", "to_fixed": "to_fixed_preview"}
    pending = [artifact]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            op = item.get("op")
            if op in ("core", "builtin"):
                word = item.get("value")
                if isinstance(word, str) and word in preview_words:
                    item["value"] = preview_words[word]
            if op == "match":
                arms = item["value"]["arms"]
                item["value"] = {**item["value"], "arms": [
                    (variant, tuple("@discard" if b == "_" else b for b in binders))
                    for variant, binders in arms
                ]}
            pending.extend(item.values())
        elif isinstance(item, (list, tuple)):
            pending.extend(item)


def main():
    package_root, source_path, edition, action, *flags = sys.argv[1:]
    path = Path(source_path)
    sys.path.insert(0, package_root)
    if action == 'bpack':
        os.environ['B_PROGRAM_DIR'] = str(path.parent)
        if '--host-stage' in flags:
            stage = Path(flags[flags.index('--host-stage') + 1])
            # Both type-checking and sealing use these exact dependency builds.
            os.environ['B_CACHE_DIR'] = str(stage.parent / 'host-build')
            # The disposable reader may be inside an unrelated Git working tree.
            os.environ['GOFLAGS'] = (os.environ.get('GOFLAGS', '') + ' -buildvcs=false').strip()
        sys.path.insert(1, str(path.parent))
    else:
        sys.path.append(str(path.parent))
    from b_lang import compiler
    if edition in {"0.38", "0.39-preview"}:
        compiler.USE_NEW_WORDS = True
    compile_b = compiler.compile_b
    from b_lang.types import BError
    calls = action in ('qualified-calls', 'verified-calls')
    report_file = Path(flags[1]) if calls and len(flags) == 2 else None
    try:
        if action == 'cli':
            # For build -o the parent publishes the worker's stdout verbatim.
            # HTML declares UTF-8 even when Windows pipes use a legacy code page.
            if not sys.stdout.isatty():
                if flags[:1] == ["build"]:
                    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
                elif edition == "0.39-preview":
                    sys.stdout.reconfigure(encoding="utf-8")
            if (Path(package_root) / 'b_lang' / 'editions.py').is_file():
                # This historical CLI has its own dispatcher. Its compiler is
                # already loaded; all nested actions must reuse this same reader.
                from b_lang import editions as frozen
                frozen.select = lambda *_: edition
                if edition in {"0.38", "0.39-preview"}:
                    # Outer dispatcher already resolved flags, suffix and manifest.
                    frozen.declared = lambda *_: None
                    frozen.DEFAULT_EDITION = edition
                frozen.LIVE_EDITION = edition
                frozen.reader = lambda _: nullcontext(Path(package_root))
                frozen.HERE = Path(__file__).resolve().parent
                # Its CLI may also verify an API lock. Use the same qualification
                # protocol as the outer dispatcher with the frozen compiler.
                from b_lang import qualification as frozen_qualification
                frozen_qualification.qualify = runpy.run_path(str(frozen.HERE / 'qualification.py'))['qualify']
            from b_lang.cli import main as previous_cli
            return previous_cli(flags)
        sys.stdout.reconfigure(encoding='utf-8', newline='\n')
        if calls:
            helper = runpy.run_path(str(Path(__file__).with_name("qualification.py")))
            inputs = json.loads(Path(flags[0]).read_text(encoding="utf-8"))
            report = helper["qualify"](path, inputs, verify=action == 'verified-calls')
            if report_file is None:
                json.dump(report, sys.stdout, ensure_ascii=False, allow_nan=False)
            else:
                report_file.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            return 0
        source = path.read_text(encoding='utf-8')
        if '--with' in flags:
            from b_lang.revisions import attach_delta
            source = attach_delta(source, Path(flags[flags.index('--with') + 1]).read_text(encoding='utf-8'))
        options = {'base_dir': path.parent} if 'base_dir' in inspect.signature(compile_b).parameters else {}
        result = compile_b(source, strict='--strict' in flags, **options)
        if action == 'js-exact':
            if edition != '0.39-preview':
                raise BError("E_BACKEND", "js-exact requires edition 0.39-preview")
            exporter = runpy.run_path(str(Path(__file__).with_name("_preview_js_exact.py")))
            sys.stdout.write(exporter["ExactJS"]().lower(result.optimized_ir))
            return 0
        if action == 'linked-run':
            bridge = runpy.run_path(str(Path(__file__).with_name("linked_host.py")))
            bridge["run"](result, path, flags[1], flags[0], json.loads(flags[2]))
            return 0
        if hasattr(result, 'ir'):
            ir = getattr(result, 'optimized_ir', result.ir) if '--optimized' in flags else result.ir
            artifact = ir.to_dict()
        else:
            artifact = early_ir(result)
        if action in ('link-ir', 'bpack'):
            runpy.run_path(str(Path(__file__).with_name("source_abi.py")))["attach"](artifact, source)
        if edition == "0.39-preview":
            mark_preview_comb(artifact)
        artifact.update(language_edition=edition, execution_rules=2 if edition == '0.1' else 1)
        if action == 'bpack':
            if '--host-stage' in flags:
                helper = runpy.run_path(str(Path(__file__).with_name('bpack_host_build.py')))
                helper['seal_hosts'](artifact, stage, preview=edition == '0.39-preview',
                                     go_native='--go-native' in flags, go_linked='--go-linked' in flags)
            code = result.source
            if '--bindings' in flags:
                names = json.loads(flags[flags.index('--bindings') + 1])
                helper = runpy.run_path(str(Path(__file__).with_name('linked_host.py')))
                code = helper['bound_source'](code, names)
            artifact = {'bir': artifact, 'python': code}
        json.dump(artifact, sys.stdout, ensure_ascii=False, allow_nan=False)
    except (BError, ValueError, OSError, ImportError, AttributeError) as exc:
        if report_file is not None and isinstance(exc, BError):
            report_file.write_text(json.dumps({"code": exc.code, "message": exc.message}), encoding='utf-8')
        else:
            print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
