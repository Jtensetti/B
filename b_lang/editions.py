"""Select source semantics independently of the installed tool and BIR wire version."""
import base64
from contextlib import contextmanager
import hashlib
import json
import lzma
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

from .types import BError

# Unmarked source published through B 0.33 keeps this edition on future tools.
DEFAULT_EDITION = '0.33'
# Newly emitted artifacts from the contemporary hosted and native readers.
LIVE_EDITION = '0.37'
HERE = Path(__file__).resolve().parent
READERS = HERE / 'editions'


def catalog():
    return json.loads((READERS / 'catalog.json').read_text(encoding='utf-8'))


def declared(file, explicit=None):
    """Return the explicit or manifest edition, or None for unmarked programs."""
    edition = explicit
    if edition is None:
        for directory in file.resolve().parents:
            manifest = directory / 'b.toml'
            if manifest.is_file():
                try:
                    edition = tomllib.loads(manifest.read_text(encoding='utf-8')).get('language', {}).get('edition')
                except (ValueError, UnicodeError, AttributeError) as exc:
                    raise BError('E_EDITION', f'{manifest}: {exc}') from exc
                break
    if edition is None:
        return None
    if isinstance(edition, str) and edition.endswith('.0') and edition.count('.') == 2:
        edition = edition[:-2]
    if not isinstance(edition, str) or edition not in catalog():
        raise BError('E_EDITION', f'Unknown source edition {edition!r}. Use b editions to list the bundled readers.')
    return edition


def select(file, explicit=None):
    return declared(file, explicit) or DEFAULT_EDITION


# Repairs to host tools bundled with frozen readers. They change how a reader finds
# a library on the host, never what a B program means. Each is matched exactly.
_HOST_REPAIRS = {
    'b_lang/gometa.py#exe': (b'binary = host_dir / "b-go-host"', b'binary = host_dir / "b-go-host.exe"'),
    'b_lang/rsmeta.py#exe': (b'/ "release" / "b-rust-host"', b'/ "release" / "b-rust-host.exe"'),
    'b_lang/goadapter.py#local': (b'local = target.startswith("/")', b'local = Path(target).is_absolute()'),
    'b_lang/goadapter.py#mod': (b'=> {target}\\n', b'=> {json.dumps(Path(target).as_posix(), ensure_ascii=False)}\\n'),
    'b_lang/goadapter.py#describe': (b'exe = folder / "describe"', b'exe = folder / "describe.exe"'),
    'b_lang/goadapter.py#exe': (b'exe = folder / "host"', b'exe = folder / "host.exe"'),
    'b_lang/rustadapter.py#cachexe': (b'exe = _CACHE / "bin" / folder.name',
                                      b'exe = _CACHE / "bin" / (folder.name + ".exe")'),
    # Windows absolute paths such as C:\\lib do not start with a slash.
    'b_lang/gohost/describe.go': (b'if strings.HasPrefix(target, "/") {', b'if filepath.IsAbs(target) || strings.HasPrefix(target, "/") {'),
    # Backslashes in a TOML string are escapes; Cargo reads forward slashes on Windows too.
    'b_lang/rustadapter.py': (b'path = "{target}" }}', b'path = "{target.as_posix()}" }}'),
    # Cargo names Windows executables NAME.exe.
    'b_lang/rustadapter.py#exe': (b'shutil.copy2(_CACHE / "target" / "release" / binary, exe)',
                                  b'shutil.copy2(_CACHE / "target" / "release" / (binary + (".exe" if os.name == "nt" else "")), exe)'),
}


@contextmanager
def reader(edition):
    entries = catalog()
    chain = []
    ancestor = edition
    while ancestor:
        chain.append(ancestor)
        ancestor = entries[ancestor]['parent']
    files = {}
    for name in reversed(chain):
        raw = (READERS / f'{name}.xz').read_bytes()
        if hashlib.sha256(raw).hexdigest() != entries[name]['sha256']:
            raise BError('E_EDITION', f'Damaged bundled reader for {name}')
        for path, edits in json.loads(lzma.decompress(raw)).items():
            if edits is None:
                del files[path]
            elif isinstance(edits, str):
                files[path] = edits.encode('utf-8')
            elif isinstance(edits, dict):
                files[path] = base64.b64decode(edits['base64'], validate=True)
            else:
                lines = files[path].decode('utf-8').splitlines(keepends=True)
                for start, stop, added in reversed(edits):
                    lines[start:stop] = [added]
                files[path] = ''.join(lines).encode('utf-8')
    with TemporaryDirectory(prefix='b-edition-') as tmp:
        root = Path(tmp)
        for name, source in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source)
        yield root


def _preview_option_scope(root):
    # The RHS of and runs only when the LHS is true; or runs when it is
    # false. The standalone preview already narrows those proven Options.
    path = root / "b_lang/compiler.py"
    source = path.read_bytes()
    old = (b'        if kind in ("and", "or"):\n'
           b'            left, right = self.infer(p[0], symbols), self.infer(p[1], symbols)\n')
    new = (b'        if kind in ("and", "or"):\n'
           b'            left = self.infer(p[0], symbols)\n'
           b'            rhs_scope = _narrowed(p[0], symbols, kind == "and")\n'
           b'            right = self.infer(p[1], rhs_scope)\n')
    if source.count(old) != 1:
        raise BError("E_EDITION", "Invalid Boolean scope in the preview reader")
    summary = b'                value = self.infer(raw_value, elements)\n'
    narrowed_summary = (
        b'                value_scope = (_narrowed(raw_guard, elements, True)\n'
        b'                               if raw_guard is not None else elements)\n'
        b'                value = self.infer(raw_value, value_scope)\n'
    )
    if source.count(summary) != 1:
        raise BError("E_EDITION", "Invalid summary scope in the preview reader")
    path.write_bytes(source.replace(old, new, 1).replace(summary, narrowed_summary, 1))


def _preview_optional_list_context(root):
    # A literal list is present even when its surrounding type permits none.
    # Patch only the temporary preview reader, not the frozen archive.
    path = root / "b_lang/compiler.py"
    source = path.read_bytes()
    old = (
        b'        if kind == "list":\n'
        b'            elem_expected = expected_type.args[0] if (expected_type is not None and expected_type.name == "List") else None\n'
    )
    new = (
        b'        if kind == "list":\n'
        b'            list_hint = expected_type\n'
        b'            while list_hint is not None and list_hint.name == "Option":\n'
        b'                list_hint = list_hint.args[0]\n'
        b'            elem_expected = list_hint.args[0] if (list_hint is not None and list_hint.name == "List") else None\n'
    )
    if source.count(old) != 1:
        raise BError("E_EDITION", "Invalid optional list context in the preview reader")
    path.write_bytes(source.replace(old, new, 1))


def _preview_comprehension_context(root):
    path = root / "b_lang/compiler.py"
    source = path.read_bytes()
    old = (
        b'        val_expected = expected_type.args[0] if (shape == "list" and expected_type and expected_type.name == "List") else None\n'
    )
    new = (
        b'        collection_hint = expected_type\n'
        b'        while collection_hint is not None and collection_hint.name == "Option":\n'
        b'            collection_hint = collection_hint.args[0]\n'
        b'        val_expected = None\n'
        b'        if collection_hint is not None:\n'
        b'            if shape == "list" and collection_hint.name == "List":\n'
        b'                val_expected = collection_hint.args[0]\n'
        b'            elif shape == "dict" and collection_hint.name == "Dict":\n'
        b'                val_expected = collection_hint.args[1]\n'
        b'        concrete = val_expected\n'
        b'        while concrete is not None and concrete.name == "Option":\n'
        b'            concrete = concrete.args[0]\n'
        b'        if concrete == ANY:\n'
        b'            val_expected = None\n'
    )
    if source.count(old) != 1:
        raise BError("E_EDITION", "Invalid comprehension context in the preview reader")
    path.write_bytes(source.replace(old, new, 1))

    # Avoid Python's implicit iteration of Text and tuple unpacking of
    # dictionary keys when the collection shape is only known at runtime.
    package = root / "b_lang"
    helper = "_preview_iteration.py"
    (package / helper).write_bytes((HERE / helper).read_bytes())
    runtime = package / "runtime.py"
    runtime.write_bytes(runtime.read_bytes() + b"\nfrom ._preview_iteration import preview_iter\n")
    lowering = package / "lowering.py"
    source = lowering.read_bytes()
    marker = b'        if e.data["source"] == "Dict" and len(names) == 2:'
    alias = b'            ast.alias(name="index", asname="_b_index"),'
    if source.count(marker) != 1 or source.count(alias) != 1:
        raise BError("E_EDITION", "Invalid dynamic comprehension hook in the preview reader")
    source = source.replace(marker, b'''        if e.data["source"] == "Any":
            iterable = ast.Call(func=_load("_b_iter"), args=[iterable, ast.Constant(len(names) == 2)], keywords=[])
        elif e.data["source"] == "Dict" and len(names) == 2:''', 1)
    lowering.write_bytes(source.replace(alias, alias +
        b'\n            ast.alias(name="preview_iter", asname="_b_iter"),', 1))


@contextmanager
def host_reader(edition):
    """Stage platform-specific host tools in a disposable copy of a verified reader."""
    with reader(edition) as root:
        if edition == "0.39-preview":
            _preview_option_scope(root)
            _preview_module_units(root)
            _preview_enum_guard(root)
            _preview_optional_list_context(root)
            _preview_comprehension_context(root)
            _preview_async_python(root)
            _preview_go_declarations(root)
            worker = (HERE / "node_host.cjs").read_bytes()
            for flag in (b"optionalUndefinedAsNone", b"allowNativePromiseResults",
                         b"allowByteArrayResults", b"allowTypedFloatResults"):
                prefix = b"const " + flag + b" = "
                disabled = prefix + b"false;"
                if worker.count(disabled) != 1:
                    raise BError("E_EDITION", "Invalid Node preview worker")
                worker = worker.replace(disabled, prefix + b"true;", 1)
            (root / "b_lang/node_host.cjs").write_bytes(worker)
            metadata = (HERE / "jsmeta.py").read_bytes()
            marker = b"ALLOW_PACKAGE_SUBPATHS = False"
            if metadata.count(marker) != 1:
                raise BError("E_EDITION", "Invalid Node import metadata")
            (root / "b_lang/jsmeta.py").write_bytes(metadata.replace(marker, b"ALLOW_PACKAGE_SUBPATHS = True"))
            for filename in ("goadapter.py", "gohost/describe.go", "csadapter.py"):
                (root / "b_lang" / filename).write_bytes((HERE / filename).read_bytes())
            from .host_sources import host_directory
            cs_host = host_directory("cs")
            target = root / "dotnet" / "B.CsHost" / "Program.cs"
            target.write_bytes((cs_host / "Program.cs").read_bytes())
        for key, (old, new) in _HOST_REPAIRS.items():
            if sys.platform != 'win32' and key != 'b_lang/goadapter.py#mod':
                continue
            path = root / key.split('#')[0]
            if path.is_file():
                source = path.read_bytes()
                if old in source:
                    path.write_bytes(source.replace(old, new))
        if edition == "0.39-preview":
            _preview_fallback(root)
            _preview_signed_zero_json(root)
            _preview_dict_value_context(root)
            _preview_dict_membership(root)
            _preview_read_bytes(root)
            _preview_decimal_text(root)
            _preview_json_scalars(root)
            _preview_trim(root)
            _preview_case(root)
            _preview_text_boundaries(root)
            _preview_exact_js_integer_division(root)
            _preview_exact_js_integer_arithmetic(root)
            _preview_integer_rounding(root)
            _preview_total(root)
            _preview_colors(root)
            _preview_web_guard(root)
            (root / "b_lang/composition.py").write_bytes((HERE / "composition.py").read_bytes())
        yield root


def _preview_colors(root):
    """Keep Preview's browser and Node color functions aligned with the reader."""
    from .web_types import _linearize

    # An 8-bit channel has a finite domain. Avoid engine-specific pow rounding.
    table = json.dumps([_linearize(i) for i in range(256)], separators=(",", ":")).encode()
    patches = (
        (b"const s = String(raw).trim().toLowerCase();",
         b"""if (typeof raw !== 'string') throw new Error('E_COLOR: expected Text');
  const s = (raw.charCodeAt(raw.length - 1) === 10 ? raw.slice(0, -1) : raw).toLowerCase();"""),
        (b"const h = (n) => Math.max(0, Math.min(255, Math.trunc(n))).toString(16).padStart(2, '0');",
         b"""const h = (n) => {
    if ((typeof n !== 'bigint' && !Number.isInteger(n)) || n < 0 || n > 255)
      throw new Error('E_COLOR: expected an integer in 0..255');
    return n.toString(16).padStart(2, '0');
  };"""),
        (b"function _b_lum(hexStr) {",
         b"const _b_linear_rgb = " + table + b";\nfunction _b_lum(hexStr) {"),
        (b"const s = v / 255;\n    return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);",
         b"return _b_linear_rgb[v];"),
    )
    # Older Python exports still import guard. Only Preview redirects the
    # generated import and its isolated reader to the checked version.
    changes = {
        "lowering_js.py": patches + (
            (b"if (name === 'Any' || name === 'Color' ||",
             b"if (name === 'Color') return _b_b_hex(value);\n  if (name === 'Any' ||"),
        ),
        "lowering_web.py": patches,
        "runtime.py": (
            (b'    if typ.name in ("Color", "Style",',
             b'    if typ.name == "Color":\n        return b_hex(value)\n    if typ.name in ("Style",'),
            (b"def b_rgb(", b"preview_guard = guard\n\n\ndef b_rgb("),
        ),
        "lowering.py": (
            (b'ast.alias(name="guard", asname="_b_guard")',
             b'ast.alias(name="preview_guard", asname="_b_guard")'),
        ),
    }
    for filename, replacements in changes.items():
        path = root / "b_lang" / filename
        source = path.read_bytes()
        for old, new in replacements:
            if source.count(old) != 1:
                raise BError("E_EDITION", f"Invalid color hook in {filename}")
            source = source.replace(old, new)
        path.write_bytes(source)


def _preview_web_guard(root):
    # The archived browser reader used a pass-through stub. Share the
    # staged JS guard and variant descriptors, including nested JSON checks.
    package = root / "b_lang"
    js = (package / "lowering_js.py").read_bytes()
    path = package / "lowering_web.py"
    source = path.read_bytes()
    start, end = b"function _b_guard(value, type) {", b"function _b_record_with("
    stub = b"function _b_guard(val, _t) { return val; }"
    variants = b"        variants = [[enum.name,"
    until = b"        display_types = {}"
    records = b'        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS, f"const _b_records = new Map({json.dumps(records)});"]\n'
    if (any(js.count(x) != 1 for x in (start, end, variants, until))
            or source.count(stub) != 1 or source.count(records) != 1):
        raise BError("E_EDITION", "Invalid Preview web boundary hook")
    guard = js[js.index(start):js.index(end)]
    init = js[js.index(variants):js.index(until)].replace(b"lines.append(", b"js_lines.append(")
    path.write_bytes(source.replace(stub, guard).replace(records, records + init))


def _preview_module_units(root):
    # Unit erasure happens before BIR generation. Retain the checked dimensions
    # of each module's own functions for the caller's dimension pass.
    compiler = root / "b_lang/compiler.py"
    source = compiler.read_text(encoding="utf-8")
    imports = '''        for statement in parsed:
            if statement.kind == "import_b":
                self._import_b_module(statement.parts[0], statement.parts[1])
'''
    check = '''        parsed = check_units(to_checks(parsed))
        for unit, provenance in sorted(BORROWED.items()):
            self.assumptions.append(f"unit {unit} from {provenance}: definition borrowed, not checked by B")
'''
    replacements = (
        # Unit erasure inserts decimal operations, not source calls. Resolving
        # these through the vocabulary would reject retired spellings or let
        # a user-defined function capture the compiler-generated operation.
        ("        kind, p = ex.kind, ex.parts\n", '''        kind, p = ex.kind, ex.parts
        if kind == "unit_money":
            return self._infer_builtin(p[0], p[1], symbols, expected_type, canonical=True)
'''),
        (check + imports, '        self.dimensions, self.scales = {}, {}\n' + imports + check.replace(
            "check_units(to_checks(parsed))", "check_units(to_checks(parsed), self.dimensions, self.scales)")),
        ("        sub_compiled = sub.compile(sub_source)\n", '''        sub_compiled = sub.compile(sub_source)
        for name, spec in sub.scales.items():
            if name in self.scales and self.scales[name] != spec:
                raise BError("E_UNIT", f"Conflicting imported scales for {name}")
            self.scales[name] = spec
        for name, (params, result) in sub.dimensions.items():
            if "." not in name and (any(params) or result):
                self.dimensions[f"{alias}.{name}"] = (params, result)
'''),
        ("            if base not in self.units:\n",
         "            from .units import UNITS\n            if base not in self.units and base not in UNITS:\n"),
        ("            root_dim, base_scale = self.units[base]\n            scale = factor * base_scale\n            from .units import UNITS\n",
         "            from fractions import Fraction\n"
         "            root_dim, base_scale = self.units.get(base, (base, 1))\n"
         "            scale = Fraction(str(factor)) * Fraction(base_scale)\n"),
        # Preserve decimal tag ratios through chains of declarations and
        # imported scales. Round once at the runtime Float boundary.
        ("            factor = src_scale / dst_scale\n",
         "            from fractions import Fraction\n"
         "            factor = float(Fraction(src_scale) / Fraction(dst_scale))\n"),
        ("units_ir = tuple((n, b, s) for n, (b, s) in sorted(self.units.items()))",
         "units_ir = tuple((n, b, float(s)) for n, (b, s) in sorted(self.units.items()))"),
    )
    for old, new in replacements:
        if source.count(old) != 1:
            raise BError("E_EDITION", "Invalid Preview module dimension hook")
        source = source.replace(old, new, 1)
    compiler.write_bytes(source.encode("utf-8"))

    units = root / "b_lang/units.py"
    source = units.read_text(encoding="utf-8")
    replacements = (
        ('return Expr("invoke", (Expr("name", (f"money_{kind}",)), (a, b)))',
         'return Expr("unit_money", (f"money_{kind}", (a, b)))'),
        ('    found = borrowed(name)\n', '''    local = _scales.get()
    if name in local:
        return local[name]
    found = borrowed(name)
'''),
        ('''            if isinstance(target, Expr) and target.kind == "name" and target.parts[0] in self.signatures:
                name = target.parts[0]
''', '''            name = _dotted(target)
            if name in self.signatures:
'''),
        ('''            return node.kind in ("quantity", "convert") or any(visit(p) for p in node.parts)
''', '''            if node.kind == "let_expr" and type_dimension(node.parts[1]) is not None:
                return True
            if node.kind == "locals" and any(type_dimension(t) is not None for _, t, _ in node.parts[0]):
                return True
            return node.kind in ("quantity", "convert") or any(visit(p) for p in node.parts)
'''),
        ('''def check(statements: list[Stmt]) -> list[Stmt]:
''', '''from contextvars import ContextVar
from math import isfinite

_scales = ContextVar("module_scales", default={})


def check(statements, signatures=None, scales=None):
    # Extend only the current file's physical vocabulary. Semantic tags
    # without a physical base continue to use ordinary type checking.
    if scales is None:
        scales = {}
    for statement in statements:
        if statement.kind == "unit_scale":
            name, factor, base = statement.parts
            if factor <= 0 or not isfinite(factor):
                raise BError("E_UNIT", f"Unit scale factor for {name} must be finite and positive")
            parent = scales.get(base, UNITS.get(base))
            if parent and name not in UNITS:
                multiplier, dimension, offset = parent
                scales[name] = (F(str(factor)) * multiplier, dimension, offset)
    token = _scales.set(scales)
    try:
        return _check(statements, {} if signatures is None else signatures)
    finally:
        _scales.reset(token)


def _check(statements, signatures):
'''),
        ("    if not _uses_units(statements):\n        return statements\n    signatures = {}\n",
         "    if not signatures and not _uses_units(statements):\n        return statements\n"),
    )
    for old, new in replacements:
        if source.count(old) != 1:
            raise BError("E_EDITION", "Invalid Preview physical scale hook")
        source = source.replace(old, new, 1)
    units.write_bytes(source.encode("utf-8"))


def _preview_async_python(root):
    # The enabled discovery and lowering are staged only for preview. Keep
    # published readers and pre-existing Hives exactly as they were.
    package = root / "b_lang"
    discovery = (HERE / "discovery.py").read_bytes()
    for flag in (b"ALLOW_ASYNC_PYTHON_DISCOVERY", b"ALLOW_SCALAR_NEWTYPE_DISCOVERY", b"ALLOW_PYTHON_STUB_DISCOVERY"):
        marker = flag + b" = False"
        if discovery.count(marker) != 1:
            raise BError("E_EDITION", "Invalid Python preview discovery")
        discovery = discovery.replace(marker, flag + b" = True", 1)
    (package / "discovery.py").write_bytes(discovery)
    (package / "pyasync.py").write_bytes((HERE / "pyasync.py").read_bytes())
    runtime_path = package / "runtime.py"
    source = runtime_path.read_bytes()
    marker = b"def py_module(path: str):\n"
    if source.count(marker) != 1:
        raise BError("E_EDITION", "Invalid Python preview runtime")
    runtime_path.write_bytes(source.replace(marker, b"from .pyasync import py_preview_call\n\n\n" + marker, 1))

    lowering_path = package / "lowering.py"
    source = lowering_path.read_bytes()
    before = b'        if op == "call":\n'
    after = before + (
        b'            if (e.foreign_path or "").startswith("py:"):\n'
        b'                return ast.Call(func=_load("_b_py_preview_call"),\n'
        b'                                args=[self.expr(x) for x in children], keywords=[])\n'
    )
    marker = b'            ast.alias(name="py_module", asname="_b_py"),\n'
    if source.count(before) != 1 or source.count(marker) != 1:
        raise BError("E_EDITION", "Invalid Python coroutine preview lowering")
    lowering_path.write_bytes(source.replace(before, after, 1).replace(
        marker, marker + b'            ast.alias(name="py_preview_call", asname="_b_py_preview_call"),\n', 1))



def _preview_fallback(root):
    # A None-typed left side always uses the fallback, but still evaluates
    # once. Only patch the staged preview reader; frozen editions keep meaning.
    path = root / "b_lang/compiler.py"
    source = path.read_bytes()
    old = (b'        if kind == "coalesce":\n'
           b'            left = self.infer(p[0], symbols)\n')
    new = old + (
        b'            if left.type == NONE:\n'
        b'                right = self.infer(p[1], symbols)\n'
        b'                const = right.constant if left.constant is None else NOT_CONST\n'
        b'                result = self.val(right.type, "coalesce", left.node, right.node, constant=const)\n'
        b'                result.known_fields = right.known_fields\n'
        b'                return result\n'
    )
    if source.count(old) != 1:
        raise BError("E_EDITION", "Invalid fallback in the preview reader")
    source = source.replace(old, new, 1)
    # An empty literal can inherit a matching collection's element type,
    # not turn a scalar into a list or a list into a dictionary.
    empty = (b'                empty = p[1].kind in ("list", "dict") and not p[1].parts\n'
             b'                if not empty and self._common_type(left.type, right.type) == ANY and ANY not in (left.type, right.type):\n')
    same_shape = (b'                empty = (p[1].kind in ("list", "dict") and not p[1].parts\n'
                  b'                         and left.type.name == right.type.name)\n'
                  b'                if not empty and self._common_type(left.type, right.type) == ANY and ANY not in (left.type, right.type):\n')
    if source.count(empty) != 1:
        raise BError("E_EDITION", "Invalid empty fallback in the preview reader")
    path.write_bytes(source.replace(empty, same_shape, 1))


def _preview_go_declarations(root):
    # A Go host only has dispatch cases for discovered signatures. An
    # unchecked "on error" declaration could turn a missing call into none.
    path = root / "b_lang/compiler.py"
    source = path.read_bytes()
    marker = b"            if any(t in (NONE, MODULE) for t in (*inner.params, inner.result)):"
    if source.count(marker) != 1:
        raise BError("E_EDITION", "Invalid preview Go declaration hook")
    alias = b'foreign=alias if alias and alias.startswith("js:") else None,'
    if source.count(alias) != 1:
        raise BError("E_EDITION", "Invalid preview Go alias hook")
    source = source.replace(alias, alias.replace(b'"js:"', b'("js:", "go:")'))
    path.write_bytes(source.replace(marker, (
        b'            if fullname.startswith("go:"):\n'
        b'                raise BError("E_FOREIGN", f"{path} has no supported Go signature")\n'
    ) + marker))


def _preview_signed_zero_json(root):
    helper = "_preview_js_values.py"
    (root / "b_lang" / helper).write_bytes((HERE / helper).read_bytes())
    # Use the same recursive renderer for dynamic and typed JSON. Compact
    # output must retain negative zero and the order of numeric text keys.
    original = b"function _b_b_json_encode(x) { return JSON.stringify(x); }\n"
    preview = b"function _b_b_json_encode(x) { return _b_render(x, null, 'compact'); }\n"
    for filename in ("lowering_js.py", "lowering_web.py"):
        path = root / "b_lang" / filename
        source = path.read_bytes()
        if source.count(original) != 1:
            raise BError("E_EDITION", "Invalid preview JSON encoding hook")
        from ._preview_output import render_source
        source = source.replace(original, preview.replace(b"\\", b"\\\\"), 1)
        path.write_bytes(render_source(source, filename == "lowering_web.py", BError))


def _preview_read_bytes(root):
    # Do not reserve read_bytes as a word. A user function with that
    # name still wins, and historical source readers remain unchanged.
    patches = {
        "compiler.py": (
            b'        if name == "stdin_text":\n',
            b'        if name == "read_bytes":\n'
            b'            if raw_args:\n'
            b'                raise BError("E_ARITY", f"read_bytes expects 0 arguments, got {len(raw_args)}")\n'
            b'            return self.val(Type("List", (INT,)), "builtin", data="stdin_bytes")\n'
        ),
        "lowering.py": (
            b'    "stdin_text": "_b_b_stdin_text",\n',
            b'    "stdin_bytes": "_b_b_stdin_bytes",\n'
            b'    "stdin_text_preview": "_b_b_stdin_text_preview",\n'
        ),
        "lowering_js.py": (
            b'function _b_b_stdin_text() { return fs.readFileSync(0, \'utf8\'); }\n',
            rb'''let _b_pending = Buffer.alloc(0);
function _b_take_input() {
  const rest = fs.readFileSync(0);
  if (!_b_pending.length) return rest;
  const bytes = Buffer.concat([_b_pending, rest]);
  _b_pending = Buffer.alloc(0);
  return bytes;
}
function _b_next_line() {
  const parts = [];
  for (;;) {
    if (!_b_pending.length) {
      const buf = Buffer.allocUnsafe(8192);
      const n = fs.readSync(0, buf, 0, buf.length, null);
      if (!n) break;
      _b_pending = buf.subarray(0, n);
    }
    const lf = _b_pending.indexOf(10);
    if (lf < 0) {
      parts.push(_b_pending);
      _b_pending = Buffer.alloc(0);
    } else {
      parts.push(_b_pending.subarray(0, lf));
      _b_pending = _b_pending.subarray(lf + 1);
      break;
    }
  }
  const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  return decoder.decode(Buffer.concat(parts)).replace(/\\r+$/, '');
}
function _b_b_stdin_bytes() { return Array.from(_b_take_input()); }
function _b_b_stdin_text_preview() {
  const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  return decoder.decode(_b_take_input()).replace(/\\r\\n?/g, '\\n');
}
'''
        ),
        "runtime.py": (
            b'def b_stdin_text() -> str:\n',
            b'from ._preview_stdin import b_preview_stdin_text, b_stdin_bytes, preview_read_line\n\n\n'
        ),
    }
    for filename, (original, added) in patches.items():
        path = root / "b_lang" / filename
        source = path.read_bytes()
        if source.count(original) != 1:
            raise BError("E_EDITION", f"Invalid binary input preview hook in {filename}")
        path.write_bytes(source.replace(original, added + original, 1))
    path = root / "b_lang/lowering_js.py"
    source = path.read_bytes()
    marker = b'            if data == "to_json":\n'
    if source.count(marker) != 1:
        raise BError("E_EDITION", "Invalid Preview input line hook")
    path.write_bytes(source.replace(marker, b'            if data == "read_line" and not self._web_target:\n'
                                            b'                return "_b_next_line()"\n' + marker, 1))
    for filename, cls, is_web in (("lowering_js.py", "JavaScriptLowerer(ValueFlow)", False),
                                  ("lowering_web.py", "WebLowerer(JavaScriptLowerer)", True)):
        path = root / "b_lang" / filename
        source = path.read_bytes()
        marker = f"class {cls}:\n".encode()
        if source.count(marker) != 1:
            raise BError("E_EDITION", "Invalid Preview input target hook")
        path.write_bytes(source.replace(marker, marker + f"    _web_target = {is_web}\n".encode(), 1))
    (root / "b_lang/_preview_stdin.py").write_bytes((HERE / "_preview_stdin.py").read_bytes())
    compiler = root / "b_lang/compiler.py"
    source = compiler.read_bytes()
    marker = b'return self.val(TEXT, "builtin", data="stdin_text")'
    if source.count(marker) != 1:
        raise BError("E_EDITION", "Invalid strict text input preview hook")
    compiler.write_bytes(source.replace(marker, marker.replace(b"stdin_text", b"stdin_text_preview"), 1))
    # Generated Python imports the same helpers from the installed runtime.
    path = root / "b_lang/lowering.py"
    source = path.read_bytes()
    replacements = (
        (b'ast.alias(name="read_line", asname="_b_read_line")',
         b'ast.alias(name="preview_read_line", asname="_b_read_line")'),
        (b'ast.alias(name=f"b_{bname}", asname=_BUILTIN_MAP[bname])',
         b'ast.alias(name="b_preview_stdin_text" if bname in ("stdin_text", "stdin_text_preview") else f"b_{bname}", asname=_BUILTIN_MAP[bname])'),
    )
    for before, after in replacements:
        if source.count(before) != 1:
            raise BError("E_EDITION", "Invalid Python binary input lowering in preview")
        source = source.replace(before, after, 1)
    path.write_bytes(source)
    path = root / "b_lang/effects.py"
    source = path.read_bytes()
    marker = b'(("builtin", "stdin_text"), ("core", "read_line"))'
    if source.count(marker) != 1:
        raise BError("E_EDITION", "Invalid binary input effect in preview")
    path.write_bytes(source.replace(marker, b'(("builtin", "stdin_text"), ("builtin", "stdin_text_preview"), ("builtin", "stdin_bytes"), ("core", "read_line"))', 1))


def _preview_decimal_text(root):
    # Both emitted frontends use the same frozen decimal digit table, not
    # the Unicode version bundled with the installed Python interpreter.
    directory = root / "b_lang"
    helper = (HERE / "_preview_decimal_text.py").read_bytes()
    marker = b"_FROZEN_ZEROES = ()"
    if helper.count(marker) != 1:
        raise BError("E_EDITION", "Invalid decimal table hook")
    zeroes = tuple(json.loads((HERE / "nativevm/decimal_zeroes.json").read_bytes()))
    (directory / "_preview_decimal_text.py").write_bytes(
        helper.replace(marker, b"_FROZEN_ZEROES = " + repr(zeroes).encode("ascii"), 1)
    )
    from ._preview_decimal_text import JS_FIXED_FORMAT, JS_ROUNDING, js_decimal_text

    js_fixed = b"function _b_b_to_fixed(x, d) { return Number(x).toFixed(d); }\n"
    preview_fixed = (JS_FIXED_FORMAT + JS_ROUNDING).lstrip().encode("ascii")
    patches = {
        "lowering_js.py": (js_fixed, preview_fixed),
        "lowering_web.py": (js_fixed, preview_fixed),
        "compiler.py": (
            b'            if type(d.constant) is int and d.constant < 0:\n'
            b'                raise BError("E_TYPE", "to_fixed decimals must be >= 0")\n',
            b'            from ._preview_decimal_text import MAX_FIXED_PLACES\n'
            b'            if type(d.constant) is int and d.constant < 0:\n'
            b'                raise BError("E_TYPE", "to_fixed decimals must be >= 0")\n'
            b'            if type(d.constant) is int and d.constant > MAX_FIXED_PLACES:\n'
            b'                raise BError("E_TYPE", f"show_decimals decimals must be <= {MAX_FIXED_PLACES}")\n',
        ),
        "runtime.py": (
            b"def b_to_float(value: Any) -> float:",
            b"from ._preview_decimal_text import b_preview_to_fixed, b_preview_to_float, b_preview_to_int, b_round_away_preview, b_round_even_preview\n\n\ndef b_to_float(value: Any) -> float:",
        ),
        "lowering.py": (
            b'name="b_preview_stdin_text" if bname in ("stdin_text", "stdin_text_preview") else f"b_{bname}"',
            b'name={"stdin_text": "b_preview_stdin_text", "stdin_text_preview": "b_preview_stdin_text", "to_float": "b_preview_to_float", "to_int": "b_preview_to_int", "to_fixed": "b_preview_to_fixed"}.get(bname, f"b_{bname}")',
        ),
    }
    for filename, (before, after) in patches.items():
        path = directory / filename
        source = path.read_bytes()
        if source.count(before) != 1:
            raise BError("E_EDITION", "Invalid decimal text preview hook")
        source = source.replace(before, after, 1)
        if filename == "lowering_js.py":
            # Check final Int results before exporting them as Numbers. Float
            # rounding must operate on the original IEEE value, without first
            # multiplying it by an inexact power of ten.
            old = b'return f"_b_round_int_places({args[0]}, {args[1]})"'
            new = b'return f"_b_checked_int(Number(_b_exact_round_int(BigInt({args[0]}), BigInt({args[1]}))))"'
            old_float = b'return f"(((_x, _d) => {{ const _p = Math.pow(10, _d); return _b_b_round_even(_x * _p) / _p; }})({args[0]}, {args[1]}))"'
            new_float = b'return f"_b_exact_round_float({args[0]}, BigInt({args[1]}))"'
            if source.count(old) != 1 or source.count(old_float) != 1:
                raise BError("E_EDITION", "Invalid Preview decimal rounding hook")
            source = source.replace(old, new, 1).replace(old_float, new_float, 1)
            start, end = b"function _b_round_int_places(", b"function _b_b_round_away("
            if source.count(start) != 1 or source.count(end) != 1 or source.index(start) >= source.index(end):
                raise BError("E_EDITION", "Invalid Preview integer rounding hook")
            source = source[:source.index(start)] + source[source.index(end):]
            # The Web compiler imports the same JS text-conversion helpers.
            js_float = (
                b"function _b_parse_float(text) {\n"
                b"  const s = text.trim().replace(/(?<=[0-9])_(?=[0-9])/g, '');"
            )
            js_int_start = b"function _b_parse_int(text) {\n  const s = text.trim();"
            js_int_end = b"  return value;\n}\nfunction _b_parse_float(text)"
            if any(source.count(hook) != 1 for hook in (js_float, js_int_start, js_int_end)):
                raise BError("E_EDITION", "Invalid JavaScript number text preview hook")
            source = source.replace(js_int_start,
                                    js_decimal_text(zeroes) + js_int_start.replace(b"text.trim()", b"_b_trim_numeric_text(text)"),
                                    1)
            source = source.replace(js_int_end, js_int_end.replace(b"return value;", b"return value === 0 ? 0 : value;"), 1)
            source = source.replace(js_float, js_float.replace(b"text.trim()", b"_b_normalize_decimal(text)"), 1)
        path.write_bytes(source)


def _preview_case(root):
    # Share the engine's immutable Unicode tables with the hosted and JS targets.
    directory = root / "b_lang"
    frozen = json.loads((HERE / "nativevm/unicode.json").read_bytes())
    payload = json.dumps({k: frozen[k] for k in ("upper", "lower", "cased", "ignorable")},
                         ensure_ascii=False, separators=(",", ":"))
    helper = (HERE / "_preview_case.py").read_text(encoding="utf-8")
    marker = '_CASE_DATA = ""'
    if helper.count(marker) != 1:
        raise BError("E_EDITION", "Invalid casing table hook")
    # Later frozen-edition hooks match LF bytes. Do not let text-mode
    # writes translate the generated sources to CRLF on Windows.
    (directory / "_preview_case.py").write_bytes(
        helper.replace(marker, "_CASE_DATA = " + repr(payload), 1).encode("utf-8"))

    js_wrappers = tuple(
        (f"function _b_b_str_{direction}(s) {{ return s.to{direction.title()}Case(); }}",
         f"function _b_b_str_{direction}(s) {{ return _b_frozen_case(s, {str(direction == 'upper').lower()}); }}")
        for direction in ("upper", "lower")
    )
    for name in ("lowering_js.py", "lowering_web.py"):
        path = directory / name
        source = path.read_text(encoding="utf-8")
        changes = list(js_wrappers)
        if name == "lowering_js.py":
            changes.extend((f'return f"({{args[0]}}).to{direction.title()}Case()"',
                            f'return f"_b_b_str_{direction}({{args[0]}})"')
                           for direction in ("upper", "lower"))
            end = r'        return "\n".join(lines) + "\n"'
            changes.append((end, "        add_js_case(lines)\n" + end))
        else:
            changes.append(("        # Escape </script>", "        add_js_case(js_lines)\n        # Escape </script>"))
        for old, new in changes:
            if source.count(old) != 1:
                raise BError("E_EDITION", f"Invalid casing hook in {name}")
            source = source.replace(old, new, 1)
        marker = "from __future__ import annotations\n"
        if source.count(marker) != 1:
            raise BError("E_EDITION", f"Invalid casing import hook in {name}")
        source = source.replace(marker, marker + "\nfrom ._preview_case import add_js_case\n", 1)
        path.write_bytes(source.encode("utf-8"))
    runtime = directory / "runtime.py"
    source = runtime.read_text(encoding="utf-8")
    old = ("def b_str_lower(s: str) -> str: return s.lower()\n"
           "def b_str_upper(s: str) -> str: return s.upper()")
    if source.count(old) != 1:
        raise BError("E_EDITION", "Invalid hosted casing runtime hook")
    runtime.write_bytes(source.replace(old, "from ._preview_case import b_frozen_lower as b_str_lower, b_frozen_upper as b_str_upper", 1).encode("utf-8"))
    lowering = directory / "lowering.py"
    source = lowering.read_text(encoding="utf-8")
    marker = '            if data in ("upper", "lower", "trim"):'
    if source.count(marker) != 1:
        raise BError("E_EDITION", "Invalid hosted casing lowering hook")
    lowering.write_bytes(source.replace(marker, """\
            if data in ("upper", "lower"):
                word = "str_" + data
                self._used_builtins.add(word)
                return ast.Call(func=_load(_BUILTIN_MAP[word]), args=args, keywords=[])
            if data == "trim":""", 1).encode("utf-8"))


def _preview_trim(root):
    # Text trim follows Bee's pinned whitespace table, not ECMAScript's.
    # The doubled backslashes survive the lowering modules' Python literals.
    space = json.loads((HERE / "nativevm/unicode.json").read_bytes())["space"]
    spans = []
    for lo, hi in space:
        start, end = rf"\\u{lo:04x}", rf"\\u{hi:04x}"
        spans.append(start if lo == hi else f"{start}-{end}")
    chars = "".join(spans)
    original = b"function _b_b_str_trim(s) { return s.trim(); }"
    replacement = (
        f"const _b_trim_space = /[{chars}]/;\n"
        "function _b_b_str_trim(s) {\n"
        "  let start = 0, end = s.length;\n"
        "  while (start < end && _b_trim_space.test(s[start])) ++start;\n"
        "  while (end > start && _b_trim_space.test(s[end - 1])) --end;\n"
        "  return s.slice(start, end);\n"
        "}"
    ).encode("ascii")
    for filename in ("lowering_js.py", "lowering_web.py"):
        path = root / "b_lang" / filename
        source = path.read_bytes()
        changes = [(original, replacement)]
        if filename == "lowering_js.py":
            changes.append((b'return f"({args[0]}).trim()"',
                            b'return f"_b_b_str_trim({args[0]})"'))
        for before, after in changes:
            if source.count(before) != 1:
                raise BError("E_EDITION", f"Invalid trim hook in {filename}")
            source = source.replace(before, after, 1)
        path.write_bytes(source)



def _preview_exact_js_integer_division(root):
    # Recover the truncated quotient from the signed remainder. a - r
    # moves toward zero, so both it and the final quotient remain safe Ints.
    start = b"function _b_b_div_euclid(a, b) {"
    end = b"function _b_b_scalar(x) {"
    exact = b'''function _b_div_operands(a, b) {
  if (!Number.isSafeInteger(a) || !Number.isSafeInteger(b)) {
    throw new Error('Integer division requires safe JS Int operands');
  }
  if (b === 0) throw new Error('ZeroDivisionError');
}
function _b_b_div_euclid(a, b) {
  _b_div_operands(a, b);
  const r = a % b, q = (a - r) / b;
  if (r < 0) return q + (b < 0 ? 1 : -1);
  return q === 0 ? 0 : q;
}
function _b_b_rem_euclid(a, b) {
  _b_div_operands(a, b);
  const r = a % b;
  return r === 0 ? 0 : (r < 0 ? r + Math.abs(b) : r);
}
function _b_b_rem_trunc(a, b) {
  _b_div_operands(a, b);
  const r = a % b;
  return r === 0 ? 0 : r;
}
'''
    for name in ("lowering_js.py", "lowering_web.py"):
        path = root / "b_lang" / name
        source = path.read_bytes()
        if source.count(start) != 1 or source.count(end) != 1:
            raise BError("E_EDITION", f"Invalid integer division hook in {name}")
        lo, hi = source.index(start), source.index(end)
        if lo >= hi:
            raise BError("E_EDITION", f"Invalid integer division order in {name}")
        path.write_bytes(source[:lo] + exact + source[hi:])


def _preview_exact_js_integer_arithmetic(root):
    # A result advertised as an Int must not be rounded silently by Number.
    # The signed-remainder correction adds opposite signs only, so it never
    # needs a rounded intermediate even at the edge of the safe range.
    hook = b"function _b_b_scalar(x) {"
    runtime = b'''function _b_checked_int(x) {
  if (!Number.isSafeInteger(x)) throw new Error('Int outside JavaScript exact range');
  return x === 0 ? 0 : x;
}
function _b_int_total(values) {
  let total = 0, wide = null;
  for (const value of values) {
    const x = _b_checked_int(value);
    if (wide !== null) {
      wide += BigInt(x);
    } else {
      const next = total + x;
      if (Number.isSafeInteger(next)) total = next;
      // The exact result may return to the Number range after a reversal.
      else wide = BigInt(total) + BigInt(x);
    }
  }
  return wide === null ? total : _b_checked_int(Number(wide));
}
function _b_int_arithmetic(op, left, right) {
  const a = _b_checked_int(left), b = _b_checked_int(right);
  if (op === 'add') return _b_checked_int(a + b);
  if (op === 'sub') return _b_checked_int(a - b);
  if (op === 'mul') return _b_checked_int(a * b);
  if (b === 0) throw new Error('ZeroDivisionError: division by zero');
  const r = a % b;
  if (r === 0) return 0;
  return (r < 0) !== (b < 0) ? r + b : r;
}
'''
    for name in ("lowering_js.py", "lowering_web.py"):
        path = root / "b_lang" / name
        source = path.read_bytes()
        if source.count(hook) != 1:
            raise BError("E_EDITION", f"Invalid integer arithmetic runtime hook in {name}")
        source = source.replace(hook, runtime + hook, 1)
        # Float % must adjust only opposite signs. Adding the divisor
        # unconditionally loses small residues when magnitudes differ.
        original = b"return ((a % b) + b) % b;"
        if source.count(original) != 1:
            raise BError("E_EDITION", f"Invalid Float remainder hook in {name}")
        source = source.replace(original, b"""const r = a % b;
  if (r === 0) return b < 0 ? -0 : 0;
  return (r < 0) !== (b < 0) ? r + b : r;""", 1)
        if name == "lowering_js.py":
            lower = b'        if op == "add":\n'
            extra = (
                b'        if e.typ.name == "Int" and op in ("add", "sub", "mul", "mod"):\n'
                b'            return f"_b_int_arithmetic({json.dumps(op)}, {self.expr(ch[0])}, {self.expr(ch[1])})"\n'
            )
            if source.count(lower) != 1:
                raise BError("E_EDITION", "Invalid integer arithmetic lowering hook")
            source = source.replace(lower, extra + lower, 1)
            total = b'            if data == "sum":\n'
            typed_total = (
                b'                if e.typ.name == "Int":\n'
                b'                    return f"_b_int_total({args[0]})"\n'
            )
            if source.count(total) != 1:
                raise BError("E_EDITION", "Invalid integer total lowering hook")
            source = source.replace(total, total + typed_total, 1)
            # An Int summary can cross the safe range and then return to
            # it after a reversal. Apply the range check at finalization.
            reducer = b'            if reducer in ("count", "sum"):\n'
            exact = b"""            if reducer == "sum" and e.operands[val_idx].typ == INT:
                lines.append(f"let {acc} = 0n;")
                term = self.expr(e.operands[val_idx])
                upd = f"{acc} += BigInt(_b_checked_int({term}));"
                result_entries.append(f"{json.dumps(label)}: _b_checked_int(Number({acc}))")
            elif reducer in ("count", "sum"):
"""
            if source.count(reducer) != 1:
                raise BError("E_EDITION", "Invalid integer summary lowering hook")
            source = source.replace(reducer, exact, 1)
            # These paths create Int from Float without using a binary Int
            # operator. Keep the same exact-range boundary as arithmetic.
            old = b'            return f"_b_b_{data}({args})"\n        if op == "core":'
            new = (
                b'            if e.typ.name == "Int" and data in ("to_int", "round_even_preview", "round_away_preview"):\n'
                b'                return f"_b_checked_int(_b_b_{data}({args}))"\n'
                + old
            )
            if source.count(old) != 1:
                raise BError("E_EDITION", "Invalid integer conversion lowering hook")
            source = source.replace(old, new, 1)
            for expression in ("_b_b_round_even({args[0]})", "Math.ceil({args[0]})", "Math.floor({args[0]})"):
                old = f'return f"{expression}"'.encode("ascii")
                if source.count(old) != 1:
                    raise BError("E_EDITION", f"Invalid integer rounding lowering hook: {expression}")
                source = source.replace(old, f'return f"_b_checked_int({expression})"'.encode("ascii"), 1)
        path.write_bytes(source)


def _preview_total(root):
    # Only the Preview reader gets the new binding. Earlier readers still
    # load their original lowering and builtins from the edition archive.
    package = root / "b_lang"
    helper = "_preview_total.py"
    (package / helper).write_bytes((HERE / helper).read_bytes())
    lowering = package / "lowering.py"
    source = lowering.read_bytes()
    builtin = b'            ast.alias(name="sum", asname="_b_sum"),\n'
    runtime = b'        rt_names = [\n'
    if source.count(builtin) != 1 or source.count(runtime) != 1:
        raise BError("E_EDITION", "Invalid Preview total binding")
    alias = b'            ast.alias(name="preview_total", asname="_b_sum"),\n'
    lowering.write_bytes(source.replace(builtin, b"").replace(runtime, runtime + alias))
    with (package / "runtime.py").open("ab") as module:
        module.write(b"\nfrom ._preview_total import preview_total\n")


def _preview_integer_rounding(root):
    # A new instruction protects already built artifacts from a semantic
    # change while removing double rounding for new Preview programs.
    patches = {
        "compiler.py": (
            b'            return self.val(INT, "builtin", v.node, data=name)\n'
            b'        if name in ("div_euclid", "rem_euclid", "rem_trunc"):',
            b'            op = name + "_preview"\n'
            b'            return self.val(INT, "builtin", v.node, data=op)\n'
            b'        if name in ("div_euclid", "rem_euclid", "rem_trunc"):',
        ),
        "lowering.py": (
            b'    "round_away": "_b_b_round_away",\n',
            b'    "round_away": "_b_b_round_away",\n'
            b'    "round_away_preview": "_b_b_round_away_preview",\n'
            b'    "round_even_preview": "_b_b_round_even_preview",\n',
        ),
        "preservation.py": (
            b'    "scalar", "abs", "min", "max", "round_even", "round_away",\n',
            b'    "scalar", "abs", "min", "max", "round_even", "round_away", "round_away_preview", "round_even_preview",\n',
        ),
    }
    for name in ("lowering_js.py", "lowering_web.py"):
        hook = b"function _b_b_div_euclid(a, b) {"
        patches[name] = (
            hook,
            b"""function _b_b_round_even_preview(x) { return _b_b_round_even(x); }
function _b_b_round_away_preview(x) {
  if (!Number.isFinite(x)) throw new Error('Non-finite Float');
  const whole = Math.trunc(x);
  return Math.abs(x - whole) >= 0.5 ? whole + (x >= 0 ? 1 : -1) : whole;
}
""" + hook,
        )
    for name, (old, new) in patches.items():
        path = root / "b_lang" / name
        source = path.read_bytes()
        if source.count(old) != 1:
            raise BError("E_EDITION", f"Invalid round-from-zero hook in {name}")
        path.write_bytes(source.replace(old, new, 1))


def _preview_dict_membership(root):
    # A distinct instruction keeps old compiled membership behavior intact.
    patches = {
        "compiler.py": (
            b'            return self.val(BOOL, "contains", item.node, container.node)\n',
            b'            op = "dict_key_contains_preview" if kind_ == "Dict" else "contains"\n'
            b'            return self.val(BOOL, op, item.node, container.node)\n',
        ),
        "lowering.py": (
            b'        if op == "contains":\n',
            b'        if op == "dict_key_contains_preview":\n'
            b'            test = ast.parse("lambda k, d: _b_isinstance(k, _b_str_class) and k in d", mode="eval").body\n'
            b'            return ast.Call(func=test, args=[self.expr(c) for c in children], keywords=[])\n'
            b'        if op == "contains":\n',
        ),
        "lowering_js.py": (
            b'        if op == "contains":\n',
            b'        if op == "dict_key_contains_preview":\n'
            b'            return (f"((k, d) => typeof k === \'string\' && "\n'
            b'                    f"Object.prototype.hasOwnProperty.call(d, k))({self.expr(ch[0])}, {self.expr(ch[1])})")\n'
            b'        if op == "contains":\n',
        ),
    }
    for name, (old, new) in patches.items():
        path = root / "b_lang" / name
        source = path.read_bytes()
        if source.count(old) != 1:
            raise BError("E_EDITION", f"Invalid dictionary membership hook in {name}")
        source = source.replace(old, new, 1)
        if name == "lowering.py":
            old = b'            ast.alias(name="getattr", asname="_b_getattr"),\n'
            new = old + (
                b'            ast.alias(name="isinstance", asname="_b_isinstance"),\n'
                b'            ast.alias(name="str", asname="_b_str_class"),\n'
            )
            if source.count(old) != 1:
                raise BError("E_EDITION", "Invalid dictionary membership builtin hook")
            source = source.replace(old, new, 1)
        path.write_bytes(source)


def _preview_text_boundaries(root):
    # Host and Hive use Unicode scalar boundaries and reject an empty split separator.
    split = b"function _b_b_str_split(s, sep) { return s.split(sep); }"
    replace = b"function _b_b_str_replace(s, oldS, newS) { return s.split(oldS).join(newS); }"
    split_preview = b'''function _b_b_str_split(s, sep) {
  if (sep === '') throw new Error('E_VALUE: empty separator');
  return s.split(sep);
}'''
    replace_preview = b'''function _b_b_str_replace(s, oldS, newS) {
  if (oldS !== '') return s.split(oldS).join(newS);
  if (newS === '') return s;
  let result = newS;
  for (const scalar of s) result += scalar + newS;
  return result;
}'''
    compare = b"  return a < b ? -1 : a > b ? 1 : 0;\n}"
    compare_preview = b'''  if (typeof a === 'string' && typeof b === 'string') {
    // UTF-16 order diverges when supplementary characters meet the BMP.
    for (let i = 0; i < Math.min(a.length, b.length); ++i) {
      if (a.charCodeAt(i) === b.charCodeAt(i)) continue;
      return a.codePointAt(i) < b.codePointAt(i) ? -1 : 1;
    }
    return a.length - b.length;
  }
  return a < b ? -1 : a > b ? 1 : 0;
}'''
    low = b"function _b_b_min(a, b) { return a <= b ? a : b; }"
    high = b"function _b_b_max(a, b) { return a >= b ? a : b; }"
    length = b"  if (typeof x === 'string') return Array.from(x).length;"
    length_preview = b'''  if (typeof x === 'string') {
    let count = x.length;
    // A paired UTF-16 unit is one scalar, without materializing a list.
    for (let i = 0; i + 1 < x.length; ++i) {
      const leading = x.charCodeAt(i);
      if (leading >= 0xD800 && leading <= 0xDBFF) {
        const following = x.charCodeAt(i + 1);
        if (following >= 0xDC00 && following <= 0xDFFF) { --count; ++i; }
      }
    }
    return count;
  }'''
    changes = (
        (split, split_preview),
        (replace, replace_preview),
        (compare, compare_preview),
        (length, length_preview),
        (low, low.replace(b"a <= b", b"_b_cmp(a, b) <= 0")),
        (high, high.replace(b"a >= b", b"_b_cmp(a, b) >= 0")),
    )
    for name in ("lowering_js.py", "lowering_web.py"):
        path = root / "b_lang" / name
        source = path.read_bytes()
        for before, after in changes:
            if source.count(before) != 1:
                raise BError("E_EDITION", f"Invalid text boundary hook in {name}")
            source = source.replace(before, after, 1)
        path.write_bytes(source)
    runtime = root / "b_lang/runtime.py"
    source = runtime.read_bytes()
    split_host = b"def b_str_split(s: str, sep: str) -> list[str]: return s.split(sep)"
    if source.count(split_host) != 1:
        raise BError("E_EDITION", "Invalid hosted split hook")
    runtime.write_bytes(source.replace(split_host, b'''def b_str_split(s: str, sep: str) -> list[str]:
    if not sep:
        raise BBoundaryError("E_VALUE: empty separator")
    return s.split(sep)''', 1))


def _preview_json_scalars(root):
    from ._preview_json_scalars import JS_JSON_SCALARS

    package = root / "b_lang"
    helper = "_preview_json_scalars.py"
    (package / helper).write_bytes((HERE / helper).read_bytes())
    original_js = b"function _b_b_from_json(text) { return JSON.parse(text); }"
    before = b'"builtin_from_json"'
    after = b'"builtin_from_json_preview"'
    patches = {
        "compiler.py": ((before, after),),
        "optimizer.py": ((before, after),),
        "lowering.py": ((before, after), (b'name="b_from_json"', b'name="b_preview_from_json"')),
        "runtime.py": ((b"def b_from_json(", b"from ._preview_json_scalars import b_preview_from_json\n\n\ndef b_from_json("),),
        "lowering_js.py": (
            (before, after), (original_js, JS_JSON_SCALARS),
            (b'return _js_guard(f"_b_b_from_json({self.expr(ch[0])})", e.typ)',
             b'guarded = _js_guard(f"_b_b_from_json({self.expr(ch[0])})", e.typ)\n'
             b'            return f"_b_json_unwrap({guarded})"'),
            # Validate against the original scalar kind before copying. A
            # concrete guard can widen an Int, even deep in a nested value.
            (b'Array.from(value, v => _b_guard(v, args[0]))',
             b'_b_selected_collection(Array.from(value, (_, i) => _b_guard_field(value, i, args[0])), true)'),
            (b'_b_dict(_b_entries(value).map(([k, v]) => [k, _b_guard(v, args[1])]))',
             b'_b_selected_collection(_b_keys(value).map(k => _b_guard_field(value, k, args[1])), false)'),
            (b"""    if (fields) return Object.fromEntries(fields.map(([key, fieldType]) => {
      if (Object.hasOwn(value, key)) return [key, _b_guard(value[key], fieldType)];
      if (fieldType[0] === 'Option') return [key, null];
      throw new TypeError(`Missing field ${key} for record ${name}`);
    }));""",
             b"""    if (fields) return _b_selected_collection(fields.map(([key, fieldType]) => {
      if (Object.hasOwn(value, key)) return _b_guard_field(value, key, fieldType);
      if (fieldType[0] === 'Option') return [key, [null, fieldType]];
      throw new TypeError(`Missing field ${key} for record ${name}`);
    }), false);"""),
            (b"  if ((name === 'Int' && Number.isSafeInteger(value)) ||",
             b"  if (name === 'Float' && value instanceof _b_json_float) return value.value;\n"
             b"  if ((name === 'Int' && Number.isSafeInteger(value)) ||"),
        ),
        "lowering_web.py": ((original_js, JS_JSON_SCALARS),),
    }
    for filename, replacements in patches.items():
        path = package / filename
        source = path.read_bytes()
        for old, new in replacements:
            if source.count(old) != 1:
                raise BError("E_EDITION", f"Invalid JSON scalar hook in {filename}")
            source = source.replace(old, new, 1)
        path.write_bytes(source)


def _preview_dict_value_context(root):
    # A Dict literal checks keys as Text and passes its concrete value type
    # to each value expression, before any subsequent entry is evaluated.
    path = root / "b_lang/compiler.py"
    source = path.read_bytes()
    old = (
        b'            value_type = None\n'
        b'            for key_expr, value_expr in p:\n'
        b'                key, val = self.infer(key_expr, symbols), self.infer(value_expr, symbols)\n'
    )
    new = (
        b'            value_type = None\n'
        b'            dict_hint = expected_type\n'
        b'            while dict_hint is not None and dict_hint.name == "Option":\n'
        b'                dict_hint = dict_hint.args[0]\n'
        b'            value_hint = dict_hint.args[1] if (dict_hint is not None and dict_hint.name == "Dict") else None\n'
        b'            concrete = value_hint\n'
        b'            while concrete is not None and concrete.name == "Option":\n'
        b'                concrete = concrete.args[0]\n'
        b'            if concrete == ANY:\n'
        b'                value_hint = None\n'
        b'            for key_expr, value_expr in p:\n'
        b'                key = self.infer(key_expr, symbols)\n'
        b'                val = self.infer(value_expr, symbols, expected_type=value_hint)\n'
    )
    if source.count(old) != 1:
        raise BError("E_EDITION", "Invalid dictionary context in the preview reader")
    path.write_bytes(source.replace(old, new, 1))


def _preview_enum_guard(root):
    directory = root / "b_lang"
    helper = "_preview_enum_guard.py"
    (directory / helper).write_bytes((HERE / helper).read_bytes())
    patches = {
        "lowering_js.py": (
            (b"if (Object.hasOwn(value, '__tag') && Object.hasOwn(value, '__args')) return value;",
             b"""if (_b_enum_types.has(name)) {
      const fields = _b_enum_types.get(name).get(value.__tag);
      if (!fields || !Array.isArray(value.__args) || value.__args.length !== fields.length)
        throw new TypeError('Invalid variant at B boundary');
      const entries = fields.map((t, i) => _b_guard_field(value.__args, i, t));
      return {__tag: value.__tag, __args: _b_selected_collection(entries, true)};
    }"""),
            (b"        for s in program.statements:",
             b"""        variants = [[enum.name, [[v.name, [_descriptor(t) for _, t in v.fields]]
                                 for v in enum.variants]] for enum in program.enums]
        lines.append("const _b_enum_types = new Map(" + json.dumps(variants)
                     + ".map(([k, v]) => [k, new Map(v)]));")
        for s in program.statements:"""),
        ),
        "runtime.py": (
            (b'    if type(value) is dict and "__tag" in value and "__args" in value:',
             b'    if typ not in _EXACT_SCALARS and type(value) is dict and "__tag" in value and "__args" in value:'),
            (b"def _guard_type(value:",
             b"from ._preview_enum_guard import guard_enum\n\n\ndef _guard_type(value:"),
            (b"    if records and typ.name in records:\n        if type(value) is not dict:",
             b"    if records and typ.name in records:\n"
             b"        shape = records[typ.name]\n"
             b"        if type(shape) is dict:\n"
             b"            return guard_enum(value, shape,\n"
             b"                              lambda item, desc: _guard_type(item, _descriptor(desc), records),\n"
             b"                              lambda: _type_mismatch(value, typ))\n"
             b"        if type(value) is not dict:"),
        ),
        "lowering.py": (
            (b"self._has_records = bool(program.records)",
             b"self._has_records = bool(program.records or program.enums)"),
            (b'            body.append(ast.Assign(targets=[ast.Name(id="_b_records", ctx=ast.Store())],',
             b"            for enum in program.enums:\n"
             b"                rec_keys.append(ast.Constant(enum.name))\n"
             b"                rec_vals.append(ast.Dict(\n"
             b"                    keys=[ast.Constant(variant.name) for variant in enum.variants],\n"
             b"                    values=[ast.Constant(tuple(str(t) for _, t in variant.fields))\n"
             b"                            for variant in enum.variants],\n"
             b"                ))\n"
             b'            body.append(ast.Assign(targets=[ast.Name(id="_b_records", ctx=ast.Store())],'),
        ),
    }
    for filename, changes in patches.items():
        path = directory / filename
        source = path.read_bytes()
        for before, after in changes:
            if source.count(before) != 1:
                raise BError("E_EDITION", "Invalid enum boundary preview hook")
            source = source.replace(before, after, 1)
        path.write_bytes(source)


def invoke(file, edition, action, flags, *, capture=False):
    with host_reader(edition) as root:
        if getattr(sys, 'frozen', False):
            command = [sys.executable, '--b-edition-worker']
        else:
            command = [sys.executable, '-I', str(HERE / 'edition_worker.py')]
        return subprocess.run([*command, str(root), str(file.resolve()), edition, action, *flags],
                              stdout=subprocess.PIPE if capture else None, check=False)
