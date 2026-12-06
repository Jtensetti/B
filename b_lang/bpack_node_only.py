"""Opt-in Hive backend for a deliberately small, checked npm subset."""
import json
import os
from pathlib import Path
import tempfile

from . import bpack, bpack_node, editions
from .types import BError


def _unsupported(detail):
    return BError("E_NODE_ONLY", f"{detail}; build without --node-only for the hosted route")


_SCALARS = {"Text", "Int", "Bool", "None"}
_OPTIONS = {f"Option[{name}]" for name in ("Text", "Int", "Bool")}
_TYPES = _SCALARS | _OPTIONS | {"List[Text]"}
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
const isNativePromise = require('node:util').types.isPromise;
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


def _program(ir, *, preview=False):
    runtime = _JS
    if preview:
        runtime = runtime.replace("return v === null ? null : check(",
                                  "return v === null || v === undefined ? null : check(", 1)
        runtime += _PREVIEW_JS
    names, imports, lines = {}, {}, [runtime]
    if preview:
        lines.extend(["async function beeMain() {", "let pending;"])

    def expr(node):
        op, typ = node["op"], node["type"]
        parts = node.get("operands", [])
        value = node.get("value")
        if typ not in _TYPES:
            raise _unsupported(f"Unsupported value type {typ}")
        if op == "literal":
            if type(value) is int and abs(value) > 2**53 - 1:
                raise _unsupported("Int literal exceeds Node's exact range")
            return json.dumps(value)
        if op == "name" and value in names:
            return names[value]
        if op == "list" and typ == "List[Text]":
            return "[" + ", ".join(map(expr, parts)) + "]"
        if op == "guard":
            return f"check({expr(parts[0])}, {json.dumps(typ)})"
        if op == "coalesce":
            return f"({expr(parts[0])} ?? {expr(parts[1])})"
        if op == "call" and typ in _SCALARS | _OPTIONS:
            member = parts[0]
            module = member.get("operands", [])
            if (member["op"] == "attr" and len(module) == 1 and module[0]["op"] == "name"
                    and module[0]["value"] in imports and node.get("foreign", "").startswith("js:")):
                binding, _ = imports[module[0]["value"]]
                args = ", ".join(map(expr, parts[1:]))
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
    return "\n".join(lines) + "\n", sorted({target for _, target in imports.values()})


def _checked(source, edition):
    checked = editions.invoke(source, edition, "ir", ["--strict"], capture=True)
    if checked.returncode:
        raise _unsupported("Strict type checking failed")
    return _program(json.loads(checked.stdout), preview=edition == "0.39-preview")


def build(source, output, edition, *, storage="fast-start"):
    source, output = source.resolve(strict=True), output.resolve()
    if output.suffix.lower() != ".hive":
        raise _unsupported("Use a .hive output")
    bpack._check_outputs(output, None, [source])
    if any((parent / "b.toml").exists() for parent in source.parents) or bpack.qualification.sidecar(source).exists():
        raise _unsupported("Project manifests and API locks are not supported")
    edition = editions.declared(source, edition) or editions.LIVE_EDITION
    if edition not in {"0.37", "0.38", "0.39-preview"}:
        raise _unsupported(f"Unsupported edition {edition}")
    code, targets = _checked(source, edition)
    with tempfile.TemporaryDirectory(prefix="bee-node-only-") as directory:
        stage = Path(directory) / "payload"
        bpack_node.snapshot(source, stage, targets, edition=edition)
        node = stage / "node"
        manifest = json.loads((node / "snapshot.json").read_text(encoding="utf-8"))
        anchor = node / manifest["anchor"]
        # Check against the copied declarations, not just the host installation.
        anchor.write_bytes(source.read_bytes())
        if _checked(anchor, edition) != (code, targets):
            raise _unsupported("Source or dependency types changed while sealing")
        anchor.write_bytes(b"")
        app = anchor.with_name("program.cjs")
        app.write_text(code, encoding="utf-8")
        (node / "host.cjs").unlink()
        system, arch = bpack._platform()
        exe = "node/bin/node.exe" if os.name == "nt" else "node/bin/node"
        args = ["--no-global-search-paths", "--require", "@file:node/guard.cjs",
                "@file:" + app.relative_to(stage).as_posix()]
        bpack._archive(stage, output, edition,
                       {"os": system, "arch": arch, "entry": exe, "args": args},
                       [f"A compatible {system}/{arch} system ABI"], storage=storage)
