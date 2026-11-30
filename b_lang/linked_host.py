"""Call separately checked B libraries from a frozen hosted compiler. Uses only the standard library."""
import ast
import json
import subprocess


def run(compiled, source_file, engine, facade, names):
    module = ast.parse(compiled.source)
    try:
        from b_lang.lowering import _python_name
    except ImportError:
        def _python_name(name):
            return name
    bindings = {_python_name(name): name for name in names}
    found = set()
    for fn in module.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name not in bindings:
            continue
        call = ast.Call(func=ast.Name(id="_b_link_call", ctx=ast.Load()),
                        args=[ast.Constant(bindings[fn.name]), *(ast.Name(id=a.arg, ctx=ast.Load()) for a in fn.args.args)],
                        keywords=[])
        for statement in fn.body:
            if isinstance(statement, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_b_result" for t in statement.targets):
                statement.value = call
                break
        else:
            if len(fn.body) != 1 or not isinstance(fn.body[0], ast.Return):
                raise ValueError(f"E_LIBRARY: unrecognised function layout for {fn.name}")
            fn.body[0].value = call
        found.add(bindings[fn.name])
    if found != set(names):
        raise ValueError(f"E_API_SIGNATURE: missing host functions {sorted(set(names)-found)}")
    with subprocess.Popen([engine, "serve", str(facade)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as server:
        def remote(name, *args):
            server.stdin.write(json.dumps({"name": name, "args": args}, allow_nan=False) + "\n")
            server.stdin.flush()
            line = server.stdout.readline()
            if not line:
                raise RuntimeError(f"E_LIBRARY: B engine stopped during {name}")
            response = json.loads(line)
            if "error" in response:
                raise RuntimeError(response["error"])
            return response["value"]
        ns = {"__name__": "__main__", "__file__": str(source_file), "_b_link_call": remote}
        try:
            exec(compile(ast.fix_missing_locations(module), str(source_file), "exec"), ns)
        finally:
            server.stdin.close()
            if "_b_js_session" in ns:
                ns["_b_js_session"].close()
