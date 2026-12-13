"""Measure static host compatibility without launching providers or generated programs."""
import argparse
import ast
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
COV = runpy.run_path(str(HERE / "coverage.py"))
digest = COV["digest"]
HOSTS = re.compile(r'(?m)^\s*(?:use|adopt)\s+([^\s:]+):("[^"]+"|[^\s]+)')
NATIVE = ("experiments/bee-rust-replacement/native/", "experiments/sqlite-hive/")


def require(condition, why):
    if not condition:
        raise ValueError(why)


def metadata(commit, root):
    """Materialize only regular, tracked source and manifest inputs for static inspection."""
    archive = subprocess.check_output(["git", "-C", REPO, "archive", "--format=tar", commit,
                                       "experiments", "examples", "b_examples"])
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            name = Path(member.name)
            if not member.isfile() or not member.name.endswith((
                    ".py", ".pyi", ".go", ".rs", ".cs", ".csproj", ".d.ts", "go.mod", "go.sum",
                    "Cargo.toml", "Cargo.lock", "package.json", "package-lock.json")):
                continue
            require(not name.is_absolute() and ".." not in name.parts, "unexpected manifest path")
            data = tar.extractfile(member).read()
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            files[member.name] = digest(data)
    for path in ("packaging/native_sqlite_smoke.sh", "packaging/native_sqlite_window_smoke.sh",
                 "b_lang/go-signatures.json"):
        data = subprocess.check_output(["git", "-C", REPO, "show", f"{commit}:{path}"])
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        files[path] = digest(data)
    return digest(json.dumps(files, sort_keys=True).encode())


def native_calls(root, relative):
    """Verify names and arities against the fixture contracts, without a shared library."""
    from b_lang.model import Expr, Stmt, parse
    if relative.startswith(NATIVE[0]):
        manifest = NATIVE[0] + "compare_native.py"
        script = ast.parse((root / manifest).read_text(encoding="utf-8"))
        specs = next(ast.literal_eval(t) for t in ast.walk(script) if isinstance(t, ast.Dict)
                     and all(isinstance(v, ast.List) for v in t.values)
                     and {getattr(key, "value", None) for key in t.keys} == {"meter", "compression"})
        arity = {alias + "." + name: n for alias, functions in specs.items()
                 for name, _, _, n in functions}
    else:
        manifest = ("packaging/native_sqlite_window_smoke.sh" if "/window/" in relative
                    else "packaging/native_sqlite_smoke.sh")
        lines = (root / manifest).read_text(encoding="utf-8").splitlines()
        spec = json.loads(next(s for s in lines if s.startswith('{"library":') and '"functions":' in s))
        aliases = ("legacy", "upgraded") if relative.endswith("coexist.bee") else ("sql",)
        arity = {alias + "." + fn["name"]: fn["arity"] for alias in aliases for fn in spec["functions"]}

    def walk(node):
        if isinstance(node, Stmt) and node.kind == "example":
            yield node.parts[0], len(node.parts[1])
        elif isinstance(node, Expr) and node.kind == "invoke":
            target, args = node.parts
            if target.kind == "attr" and target.parts[0].kind == "name":
                yield target.parts[0].parts[0] + "." + target.parts[1], len(args)
        children = node.parts if isinstance(node, (Stmt, Expr)) else node
        if isinstance(children, (list, tuple)):
            for item in children:
                yield from walk(item)

    calls = list(walk(parse((root / relative).read_text(encoding="utf-8"))))
    ok = bool(calls) and all(arity.get(name) == n for name, n in calls)
    return dict(status="native_shape" if ok else "native_mismatch", manifest=manifest, calls=calls)


def declarations(folder, host):
    """Experimental source-only interface scan of the frozen local projects."""
    from b_lang import goadapter, rustadapter
    from b_lang.types import Signature, parse_descriptor
    functions = {}
    cs_types = {"string": "Text", "double": "Float", "long": "Int", "int": "Int", "bool": "Bool"}

    def declare(name, params, result):
        require(name not in functions and all(params) and result, "unsupported provider signature")
        signature = Signature(tuple(map(parse_descriptor, params)), parse_descriptor(result))
        functions[name] = SimpleNamespace(signature=signature)

    if host == "go":
        for file in sorted(folder.glob("*.go")):
            for name, args, output in re.findall(
                    r"(?m)^func ([A-Z]\w*)\(([^)]*)\) (.+?)\s*\{", file.read_text(encoding="utf-8")):
                params = [goadapter._b_type(arg.split()[1]) for arg in args.split(",") if arg.strip()]
                result = re.fullmatch(r"\((\w+), error\)", output)
                declare(name, params, goadapter._b_type(result[1] if result else output))
    elif host == "rust":
        text = (folder / "src/lib.rs").read_text(encoding="utf-8")
        for name, args, output in re.findall(r"(?m)^pub fn (\w+)\(([^)]*)\) -> (\w+)\s*\{", text):
            params = [rustadapter._map(arg.split(":")[1])[0] for arg in args.split(",") if arg.strip()]
            declare(name, params, rustadapter._map(output)[0])
    else:
        for file in sorted(folder.glob("*.cs")):
            text = file.read_text(encoding="utf-8")
            classes = re.findall(r"public static class (\w+)", text)
            require(len(classes) == 1, "unsupported C# class count")
            for output, name, args in re.findall(r"public static (\w+) (\w+)\(([^)]*)\)", text):
                params = [cs_types[arg.split()[0]] for arg in args.split(",") if arg.strip()]
                declare(classes[0] + "." + name, params, cs_types[output])
    require(len(functions) > 0, "missing provider declarations")
    return functions


def worker(root, relative):
    def audit(event, args):
        if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn")) or event == "os.system":
            raise RuntimeError("external operation blocked")
        if event == "exec":
            filename = args[0].co_filename
            if filename == "<B>" or Path(filename).is_relative_to(root):
                raise RuntimeError("foreign execution blocked")
        if event == "open" and str(args[0]).endswith(".xz") and Path(str(args[0])).parent.name == "editions":
            raise RuntimeError("archived reader blocked")

    sys.addaudithook(audit)
    sys.path.insert(0, str(REPO))
    from b_lang.cli import compile_file
    from b_lang.types import BError
    from b_lang import discovery, csadapter, goadapter, rustadapter
    source = root / relative
    if relative.startswith(NATIVE):
        return native_calls(root, relative)
    folders = [source.parent]
    if relative.startswith("experiments/shipping/solutions/"):
        folders.append(root / "experiments/shipping/workspace")
    if relative.startswith("experiments/upgrade/solutions/"):
        folders.append(root / "experiments/upgrade/lib/v2")
    if relative.startswith("experiments/sibling/"):
        folders.append(root.joinpath(*relative.split("/")[:3]))
    sys.path[:1] = [str(p) for p in (*folders, root)]
    source_text = source.read_text(encoding="utf-8")
    imports = HOSTS.findall(source_text)
    info = {}
    for host, target in imports:
        if host == "py":
            target = target.rsplit(".", 1)[0] if "adopt py:" + target in source_text else target
            spec = discovery.find_module_spec(target)
            origin = spec.origin if spec else None
            if origin and Path(origin).is_relative_to(root):
                info[target] = str(Path(origin).relative_to(root))
            elif spec is None:
                info[target] = "unavailable"
            else:
                info[target] = "installed"
    result = dict(python_sources=info)
    local = [(h, t.strip('"')) for h, t in imports
             if h in ("rust", "cs") or (h == "go" and t.startswith('"'))]
    if local:
        # Only the isolated experimental worker uses these metadata readers.
        # No host implementations or adapter executables are built or run.
        supported = {}
        result["interfaces"] = {}
        for host, target in local:
            if (host, target) == ("go", "net/url"):
                from b_lang.types import Signature, parse_descriptor
                file = "b_lang/go-signatures.json"
                specs = json.loads((root / file).read_bytes())["packages"]["net.url"]
                exports = {item["name"]: SimpleNamespace(signature=Signature(
                    tuple(map(parse_descriptor, item["params"])), parse_descriptor(item["result"])))
                    for item in specs}
                supported[host, target] = exports
                result["interfaces"][file] = sorted(exports)
                continue
            path = next((p / target for p in folders if (p / target).is_dir()), None)
            if not path or not path.resolve().is_relative_to(root):
                return dict(result, status="local_adapter_required")
            try:
                exports = declarations(path, host)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
                return dict(result, status="local_adapter_required", reason=type(exc).__name__)
            supported[host, target] = exports
            result["interfaces"][str(path.relative_to(root))] = sorted(exports)
        for lang, adapter in (("go", goadapter), ("cs", csadapter), ("rust", rustadapter)):
            adapter.describe = lambda name, key=lang: supported[key, name]
    try:
        compiled = compile_file(source)
        code = compiled.source.encode("utf-8")
        compile(code, "<generated>", "exec")
        return dict(result, status="interface_generated" if local else "generated",
                    language="Python", bytes=len(code), sha256=digest(code),
                    diagnostics=[d.code for d in compiled.diagnostics], assumptions=len(compiled.assumptions))
    except BError as exc:
        brief = exc.message.replace(str(root), "<tree>").replace(str(REPO), "<compiler>")
        return dict(result, status="interface_rejected" if local else "rejected", code=exc.code, reason=brief[:130])


def run(root, temp, name):
    with tempfile.TemporaryDirectory(dir=temp) as private:
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        env.update(PATH="", HOME=private, USERPROFILE=private, TMPDIR=private,
                   TEMP=private, TMP=private, BPACK_CACHE=str(Path(private) / "cache"))
        try:
            proc = subprocess.run([sys.executable, "-I", "-B", Path(__file__).resolve(), "--worker", root, name],
                                  cwd=(root / name).parent, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=30)
            if proc.returncode or proc.stderr:
                last = proc.stderr.decode(errors="replace").strip().splitlines()
                return dict(status="error", exit=proc.returncode, detail=last[-1][:160] if last else "")
            return json.loads(proc.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return dict(status="error", detail=type(exc).__name__)


def collect(temp):
    raw = (HERE / "corpus.json").read_bytes().replace(b"\r\n", b"\n")
    require(digest(raw) == COV["PLAN_SHA256"], "unexpected corpus")
    origin = json.loads(raw)["sources"][0]
    root = temp / "sources"
    COV["extract"](REPO, origin, root)
    metadata_sha = metadata(origin["commit"], root)
    rows = []
    for name in origin["files"]:
        if not name.endswith(".bee"):
            continue
        imports = HOSTS.findall((root / name).read_text(encoding="utf-8"))
        if not imports and not name.startswith(NATIVE):
            continue
        rows.append(dict(path=name, imports=imports))
    require(len(rows) == 208, "incomplete host population")
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {r["path"]: pool.submit(run, root, temp, r["path"]) for r in rows}
        for row in rows:
            row.update(jobs[row["path"]].result())
    return dict(corpus_sha256=digest(raw), metadata_sha256=metadata_sha, commit=origin["commit"],
                python=sys.version.split()[0], summary=dict(Counter(r["status"] for r in rows)),
                produced_executables=0, executed_programs=0, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "choose a new report")
    with tempfile.TemporaryDirectory(dir=args.out.resolve().parent, prefix="foreign-") as work:
        report = collect(Path(work))
    COV["write_json"](args.out, report)
    print(json.dumps(report["summary"]))
    return int(bool(report["summary"].get("error") or report["summary"].get("native_mismatch")))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(json.dumps(worker(Path(sys.argv[2]), sys.argv[3])))
    else:
        raise SystemExit(main())
