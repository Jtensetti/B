"""Opt-in Hive backend for a deliberately small, checked npm subset."""
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

from . import bpack, bpack_node, editions, qualification
from .bpack_node_launch import sealed_node_env
from .types import BError
from .bpack_workflow import WORKFLOW_LIMIT as _WORKFLOW_LIMIT, load_workflow as _load_workflow


def _unsupported(detail):
    return BError("E_NODE_ONLY", f"{detail}; build without --node-only for the hosted route")


_SCALARS = {"Text", "Int", "Bool", "None"}
_OPTIONS = {f"Option[{name}]" for name in ("Text", "Int", "Bool")}
_TYPES = _SCALARS | _OPTIONS | {"List[Text]"}
_PREVIEW_COPIED_LIST_TYPES = {
    "List[Int]", "List[Option[Int]]", "List[Option[Text]]", "List[Float]",
    "List[Bool]", "List[Option[Bool]]",
}
_PREVIEW_LIST_TYPES = {"List[Text]"} | _PREVIEW_COPIED_LIST_TYPES
_PREVIEW_MAP_TYPES = {f"Dict[Text, {name}]": name for name in ("Int", "Bool", "Text")}
_PREVIEW_COPIED_TYPES = _PREVIEW_COPIED_LIST_TYPES | set(_PREVIEW_MAP_TYPES)
_PREVIEW_RESULT_TYPES = _SCALARS | {"Float"} | _OPTIONS | _PREVIEW_LIST_TYPES | set(_PREVIEW_MAP_TYPES)
_JS = """\
'use strict';
const check = (v, t) => {
  if (t.startsWith('Option[')) return v === null ? null : check(v, t.slice(7, -1));
  if ((t === 'Text' && typeof v === 'string') ||
      (t === 'Int' && Number.isSafeInteger(v)) ||
      (t === 'Bool' && typeof v === 'boolean') ||
      (t === 'None' && v === null)) return v;
  if (t === 'List[Text]' && Array.isArray(v)) return v.map(item => check(item, 'Text'));
  throw new TypeError('Expected ' + t + ' at Bee boundary');
};
const load = name => {
  if (require('node:module').isBuiltin(name)) throw new Error('Expected npm package: ' + name);
  if (name === 'semver' && !require('semver/package.json').version.startsWith('7.'))
    throw new Error('The curated semver catalog requires version 7');
  return require(name);
};
const call = (module, member, args) => {
  if (!module || !Object.hasOwn(module, member)) throw new Error('Missing named export: ' + member);
  const fn = module[member];
  if (typeof fn !== 'function') throw new Error('Expected named function: ' + member);
  return Reflect.apply(fn, module, args);
};
const print = v => console.log(v === null ? 'None' : v === true ? 'True' : v === false ? 'False' : v === 0 ? 0 : v);
const assert = v => { if (!v) throw new Error('Bee assertion failed'); };
"""


_PREVIEW_JS = """\
// Dynamic import assimilates callable `then` exports. A private static
// import exposes the namespace as a nested value instead.
async function importBox(specifier) {
    const { registerHooks } = require('node:module');
    const workerURL = require('node:url').pathToFileURL(__filename).href;
    const source = 'import * as ns from ' + JSON.stringify(specifier) + '; export {ns};';
    const wrapper = 'data:text/javascript,' + encodeURIComponent(source);
    const hook = registerHooks({resolve(request, context, nextResolve) {
        if (request === wrapper && context.parentURL === workerURL) {
            return {url: wrapper, shortCircuit: true};
        }
        if (context.parentURL === wrapper && request === specifier) {
            return nextResolve(request, {...context, parentURL: workerURL});
        }
        return nextResolve(request, context);
    }});
    try {
        return await import(wrapper);
    } finally {
        hook.deregister();
    }
}
const loadPreview = async name => {
  if (require('node:module').isBuiltin(name) || name === 'semver') {
    return {namespace: load(name)};
  }
  let entry;
  try {
    entry = require.resolve(name);
  } catch (error) {
    if (error.code !== 'ERR_PACKAGE_PATH_NOT_EXPORTED') throw error;
    return {namespace: (await waitPreview(importBox(name))).ns};
  }
  const url = require('node:url').pathToFileURL(entry);
  const manifest = entry.endsWith('.js') ? require('node:module').findPackageJSON?.(url) : undefined;
  if (entry.endsWith('.mjs') || (manifest &&
      JSON.parse(require('node:fs').readFileSync(manifest, 'utf8').replace(/^\\uFEFF/, '')).type === 'module')) {
    const {ns: namespace} = await waitPreview(importBox(url.href));
    return {namespace: Object.hasOwn(namespace, 'module.exports') ? namespace['module.exports'] : namespace};
  }
  // Errors from module initialization must not trigger a second load.
  return {namespace: load(name)};
};
const {isPromise: isNativePromise, isUint8Array: isByteArray,
       isFloat32Array, isFloat64Array} = require('node:util').types;
const ByteArray = Uint8Array;
const FloatSnapshot = Float64Array;
const waitPreview = async value => {
  let timer;
  try {
    // Match the hosted call deadline for pending promises. In this single
    // process a synchronous library that blocks the event loop cannot be timed out.
    return await Promise.race([value, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('Node request timed out')), 10000);
    })]);
  } finally {
    clearTimeout(timer);
  }
};
"""


_PREVIEW_STDIN_JS = r"""
const readBeeInput = () => {
    const bytes = require('node:fs').readFileSync(0);
    // Keep an explicit UTF-8 BOM, check decoding, and match the hosted
    // Preview's universal newlines. File descriptor 0 remains at EOF.
    const decoder = new (require('node:util').TextDecoder)('utf-8', {fatal: true, ignoreBOM: true});
    return decoder.decode(bytes).replace(/\r\n?/g, '\n');
};
"""


def _runtime(preview):
    if not preview:
        return _JS
    maps = json.dumps(_PREVIEW_MAP_TYPES)
    return (_JS.replace("const check =", f"const previewMapTypes = {maps};\nconst check =", 1)
            .replace("  if (!module ||", """  if (member === 'default' && typeof module === 'function'
      && !Object.hasOwn(module, member)) return Reflect.apply(module, undefined, args);
  if (!module ||""", 1)
            .replace("return v === null ? null : check(",
                        "return v === null || v === undefined ? null : check(", 1)
            .replace("if (t === 'List[Text]' && Array.isArray(v)) return v.map(item => check(item, 'Text'));", """const valueType = previewMapTypes[t];
  if (typeof valueType === 'string' && v !== null && typeof v === 'object') {
    const proto = Object.getPrototypeOf(v);
    if (proto !== null && proto !== Object.prototype) throw new TypeError('Expected a plain ' + t);
    return Object.fromEntries(Reflect.ownKeys(v).map(key => {
      const field = Object.getOwnPropertyDescriptor(v, key);
      if (typeof key !== 'string' || !field || !field.enumerable || !Object.hasOwn(field, 'value')) {
        throw new TypeError('Expected ' + t + ' data values');
      }
      const item = check(field.value, valueType);
      return [key, valueType === 'Int' && item === 0 ? 0 : item];
    }));
  }
  if (t === 'Float' && Number.isFinite(v)) return v;
  if (t === 'List[Int]' && isByteArray(v)) return Array.from(new ByteArray(v));
  if (t === 'List[Float]' && (isFloat32Array(v) || isFloat64Array(v))) {
    // Copy only the view, bypassing any provider-specified iterator.
    return Array.from(new FloatSnapshot(v), item => check(item, 'Float'));
  }
  if (
    Array.isArray(v) && BEE_PREVIEW_LIST_TYPES.includes(t)
  ) {
    if (Reflect.ownKeys(v).length !== v.length + 1) throw new TypeError('Expected a dense ' + t);
    const itemType = t.slice(5, -1);
    const result = [];
    for (let i = 0; i < v.length; i++) {
      const field = Object.getOwnPropertyDescriptor(v, String(i));
      if (!field || !Object.hasOwn(field, 'value')) throw new TypeError('Expected ' + t + ' data values');
      const item = check(field.value, itemType);
      result.push((itemType === 'Int' || itemType === 'Option[Int]') && item === 0 ? 0 : item);
    }
    return result;
  }""".replace("BEE_PREVIEW_LIST_TYPES", json.dumps(sorted(_PREVIEW_LIST_TYPES))), 1) + _PREVIEW_JS)


def _program(ir, *, preview=False):
    runtime = _runtime(preview)
    names, imports, lines = {}, {}, [runtime]
    uses_stdin = False
    results = _PREVIEW_RESULT_TYPES if preview else _SCALARS | _OPTIONS
    types = _PREVIEW_RESULT_TYPES if preview else _TYPES
    if preview:
        lines.extend(["async function beeMain() {", "let pending;"])

    def expr(node):
        nonlocal uses_stdin
        op, typ = node["op"], node["type"]
        parts = node.get("operands", [])
        value = node.get("value")
        if typ not in types:
            raise _unsupported(f"Unsupported value type {typ}")
        # The Preview compiler represents a negative Int literal as unary
        # minus. Admit only that constant form, with the same exact range.
        if (preview and op == "neg" and typ == "Int" and len(parts) == 1
                and parts[0]["op"] == "literal" and parts[0]["type"] == "Int"
                and type(parts[0].get("value")) is int):
            op, value = "literal", -parts[0]["value"]
        if op == "literal":
            if typ == "Float":
                try:
                    number = float(value)
                except (ValueError, TypeError, OverflowError):
                    raise _unsupported("Invalid Float literal") from None
                if not math.isfinite(number):
                    raise _unsupported("Float literal must be finite")
                return json.dumps(number)
            if type(value) is int and abs(value) > 2**53 - 1:
                raise _unsupported("Int literal exceeds Node's exact range")
            return json.dumps(value)
        if preview and op == "builtin" and value in ("stdin_text", "stdin_text_preview") and typ == "Text" and not parts:
            uses_stdin = True
            return "readBeeInput()"
        if op == "name" and value in names:
            return names[value]
        if op == "list" and typ in _PREVIEW_LIST_TYPES:
            return "[" + ", ".join(map(expr, parts)) + "]"
        if preview and op == "dict" and typ in _PREVIEW_MAP_TYPES:
            return "Object.fromEntries([" + ", ".join(
                f"[{expr(parts[i])}, {expr(parts[i + 1])}]" for i in range(0, len(parts), 2)
            ) + "])"
        if preview and op == "lookup" and parts[0]["type"] in _PREVIEW_MAP_TYPES:
            return f"((obj, key) => Object.hasOwn(obj, key) ? obj[key] : null)({expr(parts[0])}, {expr(parts[1])})"
        if op == "guard":
            return f"check({expr(parts[0])}, {json.dumps(typ)})"
        if op == "coalesce":
            return f"({expr(parts[0])} ?? {expr(parts[1])})"
        if (preview and op == "add" and typ == "Text" and len(parts) == 2
                and all(part["type"] == "Text" for part in parts)):
            # Statically Text on both sides: no JS numeric widening or coercion.
            return f"({expr(parts[0])} + {expr(parts[1])})"
        if op == "call" and typ in results:
            member = parts[0]
            module = member.get("operands", [])
            if (member["op"] == "attr" and len(module) == 1 and module[0]["op"] == "name"
                    and module[0]["value"] in imports and node.get("foreign", "").startswith("js:")):
                binding, _ = imports[module[0]["value"]]
                # Copy structured arguments at the boundary, just
                # as the hosted bridge does. A library cannot mutate Bee's list.
                args = ", ".join(
                    f"check({expr(arg)}, {json.dumps(arg['type'])})"
                    if preview and arg["type"] in _PREVIEW_COPIED_TYPES else expr(arg)
                    for arg in parts[1:]
                )
                call = f"call({binding}, {json.dumps(member['value'])}, [{args}])"
                if preview:
                    # Do not suspend a synchronous call or assimilate a value
                    # that merely looks like a Promise.
                    call = f"((pending = {call}), isNativePromise(pending) ? await waitPreview(pending) : pending)"
                return f"check({call}, {json.dumps(typ)})"
        raise _unsupported(f"Unsupported expression {op}")

    for stmt in ir["statements"]:
        op = stmt["op"]
        if op == "import" and stmt["backend"] == "js" and stmt["target"] != "node:path/posix":
            binding = f"lib{len(lines)}"
            imports[stmt["name"]] = (binding, stmt["target"])
            target = json.dumps(stmt["target"])
            loader = f"(await loadPreview({target})).namespace" if preview else f"load({target})"
            lines.append(f"const {binding} = {loader};")
        elif op == "foreign" and stmt["target"].startswith("js:"):
            continue
        elif op == "let":
            binding = f"value{len(lines)}"
            lines.append(f"const {binding} = {expr(stmt['expression'])};")
            names[stmt["name"]] = binding
        elif op in ("print", "assert"):
            value = stmt["expression"]
            if value["type"] not in _SCALARS | _OPTIONS:
                raise _unsupported(f"Unsupported {op} type {value['type']}")
            lines.append(f"{op}({expr(value)});")
        else:
            raise _unsupported(f"Unsupported statement {op}")
    if not imports:
        raise _unsupported("An npm import is required")
    if preview:
        lines.append("""}
beeMain().catch(error => {
  // Flush the diagnostic before exiting, even when stderr is a pipe.
  // Exit immediately: a dependency may leave the event loop active.
  try {
    require('node:fs').writeSync(2, require('node:util').format(error) + '\\n');
  } finally {
    process.exit(1);
  }
});""")
    if uses_stdin:
        lines.insert(1, _PREVIEW_STDIN_JS)
    return "\n".join(lines) + "\n", sorted({target for _, target in imports.values()})


def _lock_value(value, typ):
    if typ.startswith("Option["):
        return value is None or _lock_value(value, typ[7:-1])
    if typ in _PREVIEW_LIST_TYPES:
        return isinstance(value, list) and all(_lock_value(item, typ[5:-1]) for item in value)
    if typ in _PREVIEW_MAP_TYPES:
        value_type = _PREVIEW_MAP_TYPES[typ]
        return isinstance(value, dict) and all(
            type(key) is str and _lock_value(item, value_type) for key, item in value.items()
        )
    if typ == "Int":
        return type(value) is int and abs(value) <= 2**53 - 1
    return type(value) is {"Text": str, "Bool": bool, "None": type(None)}.get(typ)


def _lock_js(value, typ):
    encoded = json.dumps(value, allow_nan=False)
    return f"JSON.parse({json.dumps(encoded)})" if typ in _PREVIEW_MAP_TYPES else encoded


def _lock_operations(lock, edition):
    if not isinstance(lock, dict) or (lock.get("schema"), lock.get("version"), lock.get("edition")) != (
            "b-api-lock", 1, edition):
        raise BError("E_API_CONTRACT", f"Expected a dependency lock for source edition {edition}")
    operations = lock.get("operations")
    qualification._check_shape(operations, True)
    return operations


def _qualified_node_program(ir, lock, edition):
    operations = _lock_operations(lock, edition)
    imports = {s["name"]: s["target"] for s in ir["statements"] if s["op"] == "import"}
    symbols = {symbol["path"]: symbol for symbol in ir["foreign_symbols"]}
    used = {}

    def visit(expr):
        args = expr.get("operands", [])
        if expr["op"] == "call" and (path := expr.get("foreign")):
            method = args[0]
            target = imports[method["operands"][0]["value"]]
            binding = (target, method["value"])
            if used.setdefault(path, binding) != binding:
                raise BError("E_API_SIGNATURE", f"{path}: ambiguous checked calls")
        for arg in args:
            visit(arg)

    for stmt in ir["statements"]:
        if "expression" in stmt:
            visit(stmt["expression"])
    commands = [_runtime(True), "async function verify() {"]
    loaded = {}
    for target in imports.values():
        if target not in loaded:
            loaded[target] = f"lib{len(loaded)}"
            commands.append(f"const {loaded[target]} = (await loadPreview({json.dumps(target)})).namespace;")
    seen = set()
    for path, spec in operations.items():
        if path not in used or path not in symbols:
            raise BError("E_API_SIGNATURE", f"{path}: missing from the program's checked library calls")
        target, member = used[path]
        interface = {k: v for k, v in symbols[path].items() if k in ("signatures", "semantics")}
        if not qualification._preserves_interface(interface, spec["interface"]):
            raise BError("E_API_SIGNATURE", f"{path}: the declared interface has changed")
        signatures = interface["signatures"]
        if len(signatures) != 1 or signatures[0]["result"] not in _PREVIEW_RESULT_TYPES:
            raise _unsupported(f"{path}: API lock needs a single supported signature")
        signature = signatures[0]
        for row in spec["calls"]:
            argv = row["args"]
            if "error" in row or not signature["required"] <= len(argv) <= len(signature["parameters"]):
                raise _unsupported(f"{path}: API locks need supported return-value examples")
            required = signature["parameters"][:len(argv)]
            if any(typ not in _PREVIEW_RESULT_TYPES or not _lock_value(value, typ) for value, typ in zip(argv, required)):
                raise _unsupported(f"{path}: API lock uses unsupported argument values")
            if not _lock_value(row["output"], signature["result"]):
                raise BError("E_API_CONTRACT", f"{path}: invalid expected result in API lock")
            key = qualification.canonical(argv)
            if (path, key) in seen:
                raise BError("E_API_CONTRACT", f"{path}: duplicate input {key}")
            seen.add((path, key))
            params = ", ".join(f"check({_lock_js(value, typ)}, {json.dumps(typ)})"
                               for value, typ in zip(argv, required))
            expected = _lock_js(row["output"], signature["result"])
            result = json.dumps(signature["result"])
            message = json.dumps(f"E_API_BEHAVIOR: {path} on {key}: expected ")
            equal = ("actual.length === expected.length && actual.every((item, i) => item === expected[i])"
                     if signature["result"] in _PREVIEW_LIST_TYPES else "actual === expected")
            if signature["result"] in _PREVIEW_MAP_TYPES:
                equal = ("Object.keys(actual).length === Object.keys(expected).length && "
                         "Object.keys(expected).every(key => Object.hasOwn(actual, key) && actual[key] === expected[key])")
            commands.extend(("{",
                f"const value = call({loaded[target]}, {json.dumps(member)}, [{params}]);",
                f"const actual = check(isNativePromise(value) ? await waitPreview(value) : value, {result});",
                f"const expected = check({expected}, {result});",
                f"if (!({equal})) throw Error({message} + JSON.stringify(expected) + "
                "', observed ' + JSON.stringify(actual));", "}"))
    commands.append("""}
verify().then(() => {
  require('node:fs').writeFileSync(process.argv[2], 'verified', {flag: 'wx'});
  process.exit(0);
}, error => {
  require('node:fs').writeSync(2, error.message + '\\n');
  process.exit(1);
});""")
    return "\n".join(commands) + "\n"


def _staged_hashes(root):
    hashes = {}
    root = root.resolve(strict=True)
    for path in bpack._files(root):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[path.relative_to(root)] = digest.digest()
    return hashes


def _verify_staged_lock(root, anchor, code):
    node = root / "node"
    exe = node / "bin" / ("node.exe" if os.name == "nt" else "node")
    # Keep the probe next to the application for exactly the same resolution
    # context. It is not included in the shipped archive.
    probe = anchor.with_name("program.cjs")
    before = _staged_hashes(root)
    probe.write_text(code, encoding="utf-8")
    result = root.parent / "api-result"
    try:
        try:
            checked = subprocess.run(
                [str(exe), "--no-global-search-paths", "--require", str(node / "guard.cjs"), str(probe), str(result)],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                timeout=60, env=sealed_node_env(), cwd=anchor.parent,
            )
        except subprocess.TimeoutExpired as exc:
            raise BError("E_API_OBSERVATION", "The staged Node API check did not finish") from exc
        if checked.returncode:
            detail = checked.stderr.strip()
            prefix = "E_API_BEHAVIOR: "
            if detail.startswith(prefix):
                raise BError("E_API_BEHAVIOR", detail[len(prefix):])
            raise BError("E_API_OBSERVATION", detail or "The staged Node API check failed")
        if not result.is_file() or result.read_bytes() != b"verified":
            raise BError("E_API_OBSERVATION", "The staged Node process exited before verifying the lock")
    finally:
        probe.unlink(missing_ok=True)
        result.unlink(missing_ok=True)
    if _staged_hashes(root) != before:
        raise BError("E_API_OBSERVATION", "Copied Node files changed during API verification")


_WORKFLOW_TIMEOUT_MS = 10000
_WORKFLOW_RUNNER = r"""
const {spawnSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const [guard, app, casesPath, cap, timeout] = process.argv.slice(1);
const cases = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
for (const [i, row] of cases.entries()) {
  const result = spawnSync(process.execPath, ['--no-global-search-paths', '--require', guard, app], {
    cwd: fs.mkdtempSync(path.join(process.cwd(), 'case-')),
    input: Buffer.from(row.stdin, 'utf8'),
    timeout: Number(timeout),
    killSignal: 'SIGKILL',
    maxBuffer: Number(cap),
    windowsHide: true,
  });
  const fail = reason => {
    fs.writeSync(2, 'case ' + (i + 1) + ': ' + reason + '\n');
    process.exit(1);
  };
  if (result.error) {
    if (result.error.code === 'ETIMEDOUT') fail('program timed out');
    if (result.error.code === 'ENOBUFS') fail('program exceeded the output limit');
    fail('program could not be run');
  }
  if (result.status !== 0) fail('program did not exit successfully');
  if (result.stderr.length) fail('program wrote to stderr');
  if (!result.stdout.equals(Buffer.from(row.stdout, 'utf8'))) fail('stdout did not match');
}
fs.writeSync(1, 'verified');
"""


def _verify_workflow(stage, app, cases):
    node = stage / "node"
    exe = node / "bin" / ("node.exe" if os.name == "nt" else "node")
    before = _staged_hashes(stage)
    work = stage.parent / "workflow"
    work.mkdir()
    cases_file = work / "cases.json"
    cases_file.write_text(json.dumps(cases), encoding="utf-8")
    cwd = work / "run"
    cwd.mkdir()
    env = {"PATH": "", "BPACK_ROOT": str(stage)}
    if os.name == "nt" and "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    try:
        result = subprocess.run(
            [str(exe), "--no-global-search-paths", "-e", _WORKFLOW_RUNNER,
             str(node / "guard.cjs"), str(app), str(cases_file), str(_WORKFLOW_LIMIT), str(_WORKFLOW_TIMEOUT_MS)],
            cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90,
        )
    except subprocess.TimeoutExpired as exc:
        raise BError("E_WORKFLOW_BEHAVIOR", "Workflow check did not finish") from exc
    if result.returncode or result.stdout != b"verified" or result.stderr:
        detail = result.stderr[:256].decode("utf-8", "replace").strip()
        raise BError("E_WORKFLOW_BEHAVIOR", detail or "Workflow check did not complete successfully")
    if _staged_hashes(stage) != before:
        raise BError("E_WORKFLOW_BEHAVIOR", "Copied Node files changed during the workflow check")


def _checked(source, edition, lock=None):
    checked = editions.invoke(source, edition, "ir", ["--strict"], capture=True)
    if checked.returncode:
        raise _unsupported("Strict type checking failed")
    ir = json.loads(checked.stdout)
    code, targets = _program(ir, preview=edition == "0.39-preview")
    return code, targets, None if lock is None else _qualified_node_program(ir, lock, edition)


@contextmanager
def _node_workspace():
    # Windows can briefly retain a handle to Node after its process exits.
    directory = tempfile.TemporaryDirectory(prefix="bee-node-only-")
    attempted = False

    def close():
        nonlocal attempted
        if attempted:
            return
        attempted = True
        delays = (0.02, 0.04, 0.08, 0.16, 0.25, 0.5)
        for delay in (*delays, None):
            try:
                directory.cleanup()
                return
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (32, 33) or delay is None:
                    raise
                time.sleep(delay)

    try:
        yield Path(directory.name), close
    except BaseException as primary:
        try:
            close()
        except OSError as cleanup:
            primary.add_note(f"Node staging cleanup also failed: {cleanup}")
        raise
    else:
        close()


def build(source, output, edition, *, storage="fast-start", workflow_cases=None):
    source, output = source.resolve(strict=True), output.resolve()
    if output.suffix.lower() != ".hive":
        raise _unsupported("Use a .hive output")
    lock_path = qualification.sidecar(source)
    protected = [source, lock_path]
    if workflow_cases is not None:
        workflow_cases = workflow_cases.resolve(strict=True)
        protected.append(workflow_cases)
    bpack._check_outputs(output, None, protected)
    if any((parent / "b.toml").exists() for parent in source.parents):
        raise _unsupported("Project manifests are not supported")
    edition = editions.declared(source, edition) or editions.LIVE_EDITION
    cases = None
    if workflow_cases is not None:
        if edition != "0.39-preview":
            raise _unsupported("Workflow cases require edition 0.39-preview")
        cases = _load_workflow(workflow_cases)
    lock = None
    if lock_path.exists() or lock_path.is_symlink():
        if edition != "0.39-preview":
            raise _unsupported("API locks require edition 0.39-preview")
        try:
            lock = json.loads(lock_path.read_bytes())
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BError("E_API_CONTRACT", "The API lock is not valid JSON") from exc
        _lock_operations(lock, edition)
    if edition not in {"0.37", "0.38", "0.39-preview"}:
        raise _unsupported(f"Unsupported edition {edition}")
    code, targets, _ = _checked(source, edition)
    with _node_workspace() as (directory, before_publish):
        stage = directory / "payload"
        bpack_node.snapshot(source, stage, targets, edition=edition)
        node = stage / "node"
        manifest = json.loads((node / "snapshot.json").read_text(encoding="utf-8"))
        anchor = node / manifest["anchor"]
        # Check against the copied declarations, not just the host installation.
        anchor.write_bytes(source.read_bytes())
        staged_code, staged_targets, probe = _checked(anchor, edition, lock)
        if (staged_code, staged_targets) != (code, targets):
            raise _unsupported("Source or dependency types changed while sealing")
        anchor.write_bytes(b"")
        if probe is not None:
            _verify_staged_lock(stage, anchor, probe)
        app = anchor.with_name("program.cjs")
        app.write_text(code, encoding="utf-8")
        (node / "host.cjs").unlink()
        if cases is not None:
            _verify_workflow(stage, app, cases)
        system, arch = bpack._platform()
        exe = "node/bin/node.exe" if os.name == "nt" else "node/bin/node"
        args = ["--no-global-search-paths", "--require", "@file:node/guard.cjs",
                "@file:" + app.relative_to(stage).as_posix()]
        bpack._archive(stage, output, edition,
                       {"os": system, "arch": arch, "entry": exe, "args": args},
                       [f"A compatible {system}/{arch} system ABI"], storage=storage,
                       before_publish=before_publish)
