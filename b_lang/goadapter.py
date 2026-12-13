"""Go as a relative: read a package's exported functions with go/types, call them across a typed border.

`use go:"strings" as s` borrows the standard library package. `use go:"./geo" as geo` borrows a local Go
module next to the program (a directory with go.mod). B reads every exported, non-generic function whose
parameter and result types it can represent, and skips the rest; it never invents a signature.

Type mapping: int, sized ints and rune -> Int, float64/float32 -> Float, string -> Text, bool -> Bool,
[]T -> List[T], map[string]T -> Dict[Text, T]. A single result retains its type. Two or more results
form a structural record with positional fields v0, v1, ... . A trailing error
is handled separately, before any result is converted. A typed variadic
parameter uses one explicit final List, passed as the original Go slice.

Calls cross a JSON-lines process boundary to a host program that B generates for the package, builds
once with the local Go toolchain (no network: GOPROXY=off) and caches by content hash.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from .types import BError, Signature, Type, parse_descriptor, record_fields, record_type

_HERE = Path(__file__).with_name("gohost")
_CACHE = Path(os.environ.get("B_CACHE_DIR", Path.home() / ".cache" / "b")) / "go"
_TIME_WIRE = "@time.Time"
_DURATION_WIRE = "@time.Duration"
_QUERY_WIRE = "@net/url.Values"
_MIME_WIRE = "@net/textproto.MIMEHeader"
_HTTP_WIRE = "@net/http.Header"
_TEXT_MULTIMAPS = (_QUERY_WIRE, _MIME_WIRE, _HTTP_WIRE)
_FIXED_ARRAY = re.compile(r"\[([0-9]+)\](.+)")
_INTS = {"byte", "rune", "int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64"}


@dataclass(frozen=True)
class GoFunction:
    name: str
    params: tuple[str, ...]  # Go type strings
    results: tuple[str, ...]  # ordered Go value results, excluding a trailing error
    fails: bool  # the last Go result is an error
    signature: Signature
    outputs: tuple[int, ...] = ()  # mutable argument positions requested by the caller
    variadic: bool = False


def _go() -> str:
    exe = shutil.which("go")
    if not exe:
        raise BError("E_IMPORT", "The Go toolchain is required for go: imports (go not found)")
    return exe


def _env() -> dict:
    env = dict(os.environ)
    env.update(GOPROXY="off", GOFLAGS="-mod=mod -buildvcs=false", GOTOOLCHAIN="local", CGO_ENABLED="0")
    return env


def resolve(path: str) -> str:
    """A local package is a directory relative to the program; anything else is an import path."""
    if path.startswith(("./", "../", "/")):
        base = Path(os.environ.get("B_PROGRAM_DIR") or os.getcwd())
        target = (base / path).resolve()
        if not (target / "go.mod").is_file():
            raise BError("E_IMPORT", f"Go package {path} must be a module directory with go.mod")
        return str(target)
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", path):
        raise BError("E_IMPORT", f"Invalid Go import path {path!r}")
    return path


def _toolchain_key() -> str:
    # A cached reader uses the GOROOT it was compiled against. Its view
    # of the standard library must match the compiler building this host.
    keys = ("GOVERSION", "GOROOT", "GOOS", "GOARCH", "GOEXPERIMENT",
            "GOAMD64", "GOARM64", "GOARM", "GO386", "GOMIPS", "GOMIPS64",
            "GOPPC64", "GORISCV64", "GOWASM")
    done = subprocess.run([_go(), "env", "-json", *keys], env={**_env(), "GOWORK": "off"},
                          capture_output=True, timeout=30)
    if done.returncode:
        reason = done.stderr.decode("utf-8", "replace")[-500:]
        raise BError("E_IMPORT", f"Could not identify Go toolchain: {reason}")
    return hashlib.sha256(done.stdout).hexdigest()


def _describe_tool(toolchain: str) -> Path:
    source = (_HERE / "describe.go").read_bytes()
    folder = _CACHE / ("describe-" + hashlib.sha256(toolchain.encode() + source).hexdigest()[:24])
    exe = folder / ("describe.exe" if os.name == "nt" else "describe")
    if not exe.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "main.go").write_bytes(source)
        (folder / "go.mod").write_text("module bdescribe\n\ngo 1.22\n")
        done = subprocess.run([_go(), "build", "-o", str(exe), "."], cwd=folder, env=_env(),
                              capture_output=True, text=True, timeout=300)
        if done.returncode:
            raise BError("E_IMPORT", "Could not build B's Go describe tool: " + done.stderr[-800:])
    return exe


def _b_type(go: str, *, fixed_array: bool = False) -> str | None:
    if go in _INTS or go == _DURATION_WIRE:
        return "Int"
    if go in _TEXT_MULTIMAPS:
        return "Dict[Text, List[Text]]"
    if go in ("float64", "float32"):
        return "Float"
    if go in ("string", _TIME_WIRE):
        return "Text"
    if go == "bool":
        return "Bool"
    if go.startswith("*") and go[1:] in _INTS | {"float64", "float32", "string", "bool"}:
        # encoding/json already reads and writes nil as null and a non-nil
        # scalar pointer as the pointed-to value, with its Go width enforced.
        return f"Option[{_b_type(go[1:])}]"
    array = _FIXED_ARRAY.fullmatch(go) if fixed_array else None
    if array:
        inner = _b_type(array.group(2))
        return f"List[{inner}]" if inner else None
    if go.startswith("[]"):
        inner = _b_type(go[2:])
        return f"List[{inner}]" if inner else None
    match = re.fullmatch(r"map\[string\](.+)", go)
    if match:
        inner = _b_type(match.group(1))
        return f"Dict[Text, {inner}]" if inner else None
    return None


def _optional_collections(t: Type, *, fixed: bool = False) -> Type:
    """Map nil-capable Go slices and maps at every level, leaving scalar pointers alone."""
    if t.name not in ("List", "Dict"):
        return t
    container = Type(t.name, tuple(_optional_collections(a) for a in t.args))
    return container if fixed else Type("Option", (container,))


def _local_replacements(directory: str) -> tuple[tuple[str, str], ...]:
    mod = Path(directory, "go.mod")
    if not re.search(r"(?m)^[ \t]*replace[ \t(]", mod.read_text(encoding="utf-8")):
        return ()
    result = subprocess.run([_go(), "mod", "edit", "-json"], cwd=directory,
                            env={**_env(), "GOWORK": "off"}, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise BError("E_IMPORT", f"Could not read replacements in {mod}: {result.stderr.strip()[-600:]}")
    replacements = []
    for row in json.loads(result.stdout).get("Replace") or []:
        old, new = row["Old"], row["New"]
        if new.get("Version"):
            continue  # Only explicitly local module directories at this boundary.
        original = json.dumps(old["Path"], ensure_ascii=False)
        if old.get("Version"):
            original += " " + old["Version"]
        target = (Path(directory) / new["Path"]).resolve()
        replacements.append((original, str(target)))
    return tuple(replacements)


def _local_compiler_inputs(directory: str, replacements: tuple[tuple[str, str], ...]) -> list[Path]:
    # Go supplies the active package files, including expanded embed patterns
    # and assembly inputs. Do not glob arbitrary assets outside these modules.
    cmd = [_go(), "list", "-mod=readonly", "-deps", "-json", "."]
    result = subprocess.run(cmd, cwd=directory, env={**_env(), "GOWORK": "off"},
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise BError("E_IMPORT", f"Could not list local Go inputs: {result.stderr.strip()[-600:]}")
    roots = [Path(directory).resolve(), *(Path(path) for _, path in replacements)]
    owned = lambda p: any(p.is_relative_to(root) for root in roots)
    decoder = json.JSONDecoder()
    inputs = set()
    offset = 0
    data = result.stdout
    while offset < len(data):
        if data[offset].isspace():
            offset += 1
            continue
        package, offset = decoder.raw_decode(data, offset)
        folder = Path(package["Dir"]).resolve()
        if not owned(folder):
            continue
        for key in ("EmbedFiles", "SFiles", "SysoFiles"):
            for name in package.get(key) or []:
                path = (folder / name).resolve()
                if not owned(path):
                    raise BError("E_IMPORT", f"Local Go input is outside the declared module directories: {name}")
                inputs.add(path)
    return sorted(inputs)


def _provider_digest(directory: str, replacements: tuple[tuple[str, str], ...]) -> str:
    root = _source_digest(directory)
    if not replacements:
        return root
    inputs = [(key, path, _source_digest(path)) for key, path in replacements]
    combined = json.dumps([root, inputs], ensure_ascii=False).encode()
    return _with_compiler_inputs(combined, _local_compiler_inputs(directory, replacements))


def _with_compiler_inputs(base: bytes, paths: list[Path]) -> str:
    digest = hashlib.sha256(base)
    for path in paths:
        with path.open("rb") as file:
            digest.update(str(path).encode() + b"\0" + hashlib.file_digest(file, "sha256").digest())
    return digest.hexdigest()


_described: dict[str, tuple[str, dict[str, GoFunction]]] = {}


def describe(path: str) -> dict[str, GoFunction]:
    target = resolve(path)
    local = Path(target).is_absolute()
    replacements = _local_replacements(target) if local else ()
    digest = _provider_digest(target, replacements) if local else ""
    return _describe(path, target, replacements, digest, _toolchain_key())


def _describe(path: str, target: str, replacements: tuple[tuple[str, str], ...],
              digest: str, toolchain: str) -> dict[str, GoFunction]:
    key = toolchain + ":" + target
    cached = _described.get(key)
    if cached is not None and cached[0] == digest:
        return cached[1]
    mode = ["--module-export"] if replacements else []
    env = {**_env(), "GOWORK": "off"} if replacements else _env()
    done = subprocess.run([str(_describe_tool(toolchain)), target, *mode], capture_output=True, text=True,
                          env=env, timeout=120)
    if done.returncode:
        raise BError("E_IMPORT", f"Go package {path} could not be read: {done.stderr.strip()[-500:]}")
    functions = {}
    for f in json.loads(done.stdout)["functions"] or []:
        results = list(f["results"])
        fails = bool(results) and results[-1] == "error"
        if fails:
            results.pop()
        # go/types reports the final ...T as []T. Keep a fixed arity in
        # BIR, including for zero elements. Only the Go call expands it.
        variadic = f["variadic"]
        if variadic and (not f["params"] or not f["params"][-1].startswith("[]")):
            continue
        params = [_b_type(t, fixed_array=True) for t in f["params"]]
        values = [_b_type(t, fixed_array=True) for t in results]
        if None in values or None in params:
            continue
        # Result names are optional in Go. Bind by position and let Bee
        # canonicalize the structural record exactly as for source literals.
        kinds = [parse_descriptor(v) for v in values]
        fields = [(f"v{i}", t) for i, t in enumerate(kinds)]
        inputs = tuple(parse_descriptor(p) for p in params)
        name = f["name"]
        if results:
            result = kinds[0] if len(kinds) == 1 else record_type(fields)
            functions[name] = GoFunction(name, tuple(f["params"]), tuple(results), fails, Signature(inputs, result),
                                         variadic=variadic)
            # Keep even a single nullable result in a positional record.
            # A successful v0=none must remain distinct from "on error".
            nullable = [(field, t if wire in _TEXT_MULTIMAPS else
                         _optional_collections(t, fixed=bool(_FIXED_ARRAY.fullmatch(wire))))
                        for (field, t), wire in zip(fields, results, strict=True)]
            if nullable != fields:
                method = "nullable." + name
                functions[method] = GoFunction(method, tuple(f["params"]), tuple(results), fails,
                                               Signature(inputs, record_type(nullable)), variadic=variadic)
        # Explicit post-call copies. A fixed array parameter is passed by
        # value in Go, so writing its elements cannot update the argument.
        mutable = tuple(i for i, wire in enumerate(f["params"])
                        if wire.startswith(("[]", "map[", "*")) or wire in _TEXT_MULTIMAPS)
        if mutable:
            fields.extend((f"a{i}", inputs[i]) for i in mutable)
            method = "outputs." + name
            functions[method] = GoFunction(method, tuple(f["params"]), tuple(results), fails,
                                           Signature(inputs, record_type(fields)), mutable, variadic)
    _described[key] = (digest, functions)
    return functions


def _module_name(directory: str) -> str:
    for line in (Path(directory) / "go.mod").read_text().splitlines():
        if line.startswith("module "):
            return line.split()[1]
    raise BError("E_IMPORT", f"{directory}/go.mod has no module line")


# Go's JSON encoder normally converts byte slices into a base64 string,
# even when they are nested in another JSON collection. Bee promises lists.
_BYTE_LIST_HELPER = """\
func wireByteLists(v reflect.Value) any {
	switch v.Kind() {
	case reflect.Slice, reflect.Array:
		if v.Kind() == reflect.Slice && v.IsNil() {
			return nil
		}
		items := make([]any, v.Len())
		for i := range items {
			items[i] = wireByteLists(v.Index(i))
		}
		return items
	case reflect.Map:
		if v.IsNil() {
			return nil
		}
		items := make(map[string]any, v.Len())
		iter := v.MapRange()
		for iter.Next() {
			items[iter.Key().String()] = wireByteLists(iter.Value())
		}
		return items
	default:
		return v.Interface()
	}
}
"""


def _result_text_checks(t: Type, value="value", depth=0) -> list[str]:
    """Visit only Text leaves. Go JSON silently replaces invalid UTF-8, even in keys."""
    indent = "\t" * (depth + 2)
    # Ranging over a nil Go slice/map is safe. Validate every present
    # text leaf, even inside optional collections, before JSON encoding.
    if t.name == "Option" and t.args[0].name in ("List", "Dict"):
        t = t.args[0]
    if t.name == "Text" or (t.name == "Option" and t.args[0].name == "Text"):
        condition = (f"!beeUTF8.ValidString({value})" if t.name == "Text" else
                     f"{value} != nil && !beeUTF8.ValidString(*{value})")
        return [indent + 'if ' + condition + ' { return nil, fmt.Errorf("Go result contains invalid UTF-8") }']
    if t.name not in ("List", "Dict"):
        return []
    key, item = f"key{depth}", f"item{depth}"
    contents = _result_text_checks(t.args[-1], item, depth + 1)
    if t.name == "Dict":
        binding = f"{key}, {item}" if contents else key
        contents = _result_text_checks(t.args[0], key, depth + 1) + contents
    elif contents:
        binding = f"_, {item}"
    else:
        return []
    return [indent + f"for {binding} := range {value} {{", *contents, indent + "}"]


def _host_source(packages: dict[str, dict[str, GoFunction]]) -> str:
    combined = len(packages) > 1
    aliases = {path: f"pkg{i}" if combined else "pkg" for i, path in enumerate(sorted(packages))}
    imports = "\n".join(f'\t{alias} "{path}"' for path, alias in aliases.items())
    cases = []
    needs_byte_lists = False
    needs_time = False
    needs_query_utf8 = False
    methods = ((path, f) for path in aliases for f in packages[path].values())
    for path, f in methods:
        dispatch = f"{path}:{f.name}" if combined else f.name
        lines = [f'\tcase "{dispatch}":', f"\t\tif len(q.Args) != {len(f.params)} {{ return nil, fmt.Errorf(\"{f.name} expects {len(f.params)} arguments\") }}"]
        for i, t in enumerate(f.params):
            if t in _TEXT_MULTIMAPS:
                t = "map[string][]string"
            if t == _DURATION_WIRE:
                # encoding/json enforces Duration's signed int64 limit.
                needs_time = True
                t = "beeTime.Duration"
            if t == _TIME_WIRE:
                needs_time = True
                lines += [
                    f"\t\tvar text{i} string",
                    f"\t\tif err := json.Unmarshal(q.Args[{i}], &text{i}); err != nil {{ return nil, err }}",
                    f"\t\ta{i}, timeErr{i} := beeTime.Parse(beeTime.RFC3339Nano, text{i})",
                    f"\t\tif timeErr{i} != nil {{ return nil, timeErr{i} }}",
                ]
                continue
            array = _FIXED_ARRAY.fullmatch(t)
            if array:
                # Go's decoder silently pads or truncates fixed arrays.
                length = array.group(1)
                lines += [
                    f"\t\tvar items{i} []json.RawMessage",
                    f"\t\tif err := json.Unmarshal(q.Args[{i}], &items{i}); err != nil {{ return nil, err }}",
                    f'\t\tif items{i} == nil || len(items{i}) != {length} {{ return nil, fmt.Errorf("{f.name} argument {i+1} needs exactly {length} elements") }}',
                ]
            lines.append(f"\t\tvar a{i} {t}")
            lines.append(f"\t\tif err := json.Unmarshal(q.Args[{i}], &a{i}); err != nil {{ return nil, err }}")
        args = ", ".join(f"a{i}" for i in range(len(f.params)))
        if f.variadic:
            args += "..."
        method = f.name.rsplit(".", 1)[-1]
        invocation = f"{aliases[path]}.{method}({args})"
        names = [f"v{i}" for i in range(len(f.results))]
        lhs = ", ".join(names + (["callErr"] if f.fails else []))
        lines.append(f"\t\t{lhs} := {invocation}" if lhs else f"\t\t{invocation}")
        if f.fails:
            # Go may also return partially populated values. Never expose or
            # validate those in preference to the provider's error.
            lines.append("\t\tif callErr != nil { return nil, callErr }")
        # Record fields sort lexically. Field v10 must not take v2's type.
        names.extend(f"a{i}" for i in f.outputs)
        wires = f.results + tuple(f.params[i] for i in f.outputs)
        field_types = record_fields(f.signature.result) if f.signature.result.name == "Record" else {}
        values = []
        for i, (name, wire) in enumerate(zip(names, wires, strict=True)):
            typ = field_types[name] if field_types else f.signature.result
            value = name
            if wire == _TIME_WIRE:
                # The RFC 3339 text exchange has minute-precision offsets.
                lines += [
                    f'\t\tif _, offset := {name}.Zone(); offset%60 != 0 {{ return nil, fmt.Errorf("time.Time offset is not a whole minute") }}',
                    f"\t\tstamp{i}, timeErrOut{i} := {name}.MarshalText()",
                    f"\t\tif timeErrOut{i} != nil {{ return nil, timeErrOut{i} }}",
                ]
                value = f"string(stamp{i})"
            elif wire in _TEXT_MULTIMAPS:
                needs_query_utf8 = True
                label = wire[1:]
                if wire != _QUERY_WIRE:
                    lines.append(f'\t\tif {name} == nil {{ return nil, fmt.Errorf("{label} cannot be nil") }}')
                lines.append(f'\t\tfor key, items := range {name} {{')
                if wire != _QUERY_WIRE:
                    lines.append(f'\t\t\tif items == nil {{ return nil, fmt.Errorf("{label} value list cannot be nil") }}')
                lines += [
                    f'\t\t\tif !beeUTF8.ValidString(key) {{ return nil, fmt.Errorf("{label} contains invalid UTF-8") }}',
                    '\t\t\tfor _, item := range items {',
                    f'\t\t\t\tif !beeUTF8.ValidString(item) {{ return nil, fmt.Errorf("{label} contains invalid UTF-8") }}',
                    '\t\t\t}',
                    '\t\t}',
                ]
            else:
                checks = _result_text_checks(typ, name)
                needs_query_utf8 |= bool(checks)
                lines.extend(checks)
                if wire.endswith(("[]byte", "[]uint8")):
                    needs_byte_lists = True
                    value = f"wireByteLists(reflect.ValueOf({name}))"
            values.append(value)
        if not field_types:
            result = values[0]
        else:
            fields = ", ".join(f'"{name}": {value}' for name, value in zip(names, values, strict=True))
            result = "map[string]any{" + fields + "}"
        lines.append(f"\t\treturn {result}, nil")
        cases.append("\n".join(lines))
    query_import = '\tbeeUTF8 "unicode/utf8"\n' if needs_query_utf8 else ""
    reflect_import = '\t"reflect"\n' if needs_byte_lists else ""
    time_import = '\tbeeTime "time"\n' if needs_time else ""
    if needs_time and "time" in aliases:
        # The provider itself already imports time.
        time_import = ""
        cases = [case.replace("beeTime.", aliases["time"] + ".") for case in cases]
    byte_helper = _BYTE_LIST_HELPER if needs_byte_lists else ""
    return f'''package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
{reflect_import}{time_import}{query_import}
{imports}
)

{byte_helper}
type request struct {{
	Fn   string            `json:"fn"`
	Args []json.RawMessage `json:"args"`
}}

func call(q request) (value any, err error) {{
	defer func() {{
		if r := recover(); r != nil {{
			err = fmt.Errorf("panic: %v", r)
		}}
	}}()
	switch q.Fn {{
{chr(10).join(cases)}
	}}
	return nil, fmt.Errorf("unknown function %s", q.Fn)
}}

func main() {{
	in := json.NewDecoder(bufio.NewReader(os.Stdin))
	w := bufio.NewWriter(os.Stdout)
	out := json.NewEncoder(w)
	for {{
		var q request
		if err := in.Decode(&q); err != nil {{
			return
		}}
		value, err := call(q)
		if err != nil {{
			out.Encode(map[string]any{{"ok": false, "error": err.Error()}})
		}} else {{
			// Unsupported results such as NaN must produce a reply.
			// Otherwise the caller will wait forever for this line.
			if err := out.Encode(map[string]any{{"ok": true, "value": value}}); err != nil {{
				out.Encode(map[string]any{{"ok": false, "error": err.Error()}})
			}}
		}}
		w.Flush()
	}}
}}
'''


def _source_digest(directory: str) -> str:
    digest = hashlib.sha256()
    for file in sorted(Path(directory).rglob("*")):
        if file.is_file() and file.suffix in (".go", ".mod", ".sum"):
            digest.update(str(file.relative_to(directory)).encode() + b"\0" + file.read_bytes())
    return digest.hexdigest()


def host_for_snapshot(path: str, *, members: frozenset[str] | None = None) -> Path:
    return host(path, snapshot=True, members=members)


def _select(path, functions, members):
    if members is None:
        return functions
    if not members or not members.issubset(functions):
        raise BError("E_IMPORT", f"Go host selection disagrees with discovered functions for {path}")
    return {name: fn for name, fn in functions.items() if name in members}


def combined_snapshot(requests: dict[str, frozenset[str]]) -> Path:
    if len(requests) < 2:
        raise BError("E_IMPORT", "Expected multiple standard library packages")
    providers = {path: _select(path, describe(path), members) for path, members in requests.items()}
    return _snapshot_binary(_host_source(providers), "module bhost\n\ngo 1.22\n", [])


def _snapshot_binary(main, prefix, links):
    # During sealing, ask the active Go toolchain to validate all inputs
    # using its own build cache. A pre-existing Bee executable is not proof
    # of either its contents or the toolchain that produced it.
    _CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="compile-", dir=_CACHE) as scratch:
        build = Path(scratch)
        gomod = prefix
        for i, (original, target) in enumerate(links):
            # -trimpath alone retains absolute paths in module replacements.
            # Windows directory links may require elevated privileges.
            if os.name == "nt":
                location = json.dumps(Path(target).as_posix(), ensure_ascii=False)
            else:
                name = f"module-{i}"
                (build / name).symlink_to(target, target_is_directory=True)
                location = "./" + name
            gomod += f"replace {original} => {location}\n"
        (build / "main.go").write_text(main, encoding="utf-8")
        (build / "go.mod").write_text(gomod, encoding="utf-8")
        compiled = build / ("host.exe" if os.name == "nt" else "host")
        run = subprocess.run([_go(), "build", "-trimpath", "-ldflags=-s -w", "-o", str(compiled), "."],
                             cwd=build, env={**_env(), "GOWORK": "off"},
                             capture_output=True, text=True, timeout=600)
        if run.returncode:
            raise BError("E_IMPORT", f"Could not build the Go snapshot: {run.stderr[-1200:]}")
        with compiled.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        folder = _CACHE / ("snapshot-" + digest)
        folder.mkdir(exist_ok=True)
        exe = folder / compiled.name
        if exe.is_file() and not exe.is_symlink() and os.access(exe, os.X_OK):
            with exe.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() == digest:
                    return exe
        os.replace(compiled, exe)
        return exe


def _local_require_version(module: str) -> str:
    # This requirement is satisfied by a local replacement, not fetched.
    # Its placeholder version must still match Go's module path version.
    suffix = (r"\.v(0|[1-9][0-9]*)(?:-unstable)?$" if module.startswith("gopkg.in/")
              else r"/v([2-9]|[1-9][0-9]+)$")
    major = re.search(suffix, module)
    return f"v{major.group(1) if major else '0'}.0.0"


def host(path: str, *, snapshot: bool = False, members: frozenset[str] | None = None) -> Path:
    """Build (once) and return the host executable for a Go package."""
    target = resolve(path)
    local = Path(target).is_absolute()
    replacements = _local_replacements(target) if local else ()
    digest = _provider_digest(target, replacements) if local else ""
    toolchain = _toolchain_key()
    functions = _describe(path, target, replacements, digest, toolchain)
    if local and not replacements:
        # The host can otherwise survive changes to source that is not .go,
        # such as an embedded template or assembly selected for this platform.
        active = _local_compiler_inputs(target, ())
        if active:
            digest = _with_compiler_inputs(digest.encode(), active)
    import_path = _module_name(target) if local else target
    main = _host_source({import_path: _select(path, functions, members)})
    imports = f"\nrequire {import_path} {_local_require_version(import_path)}\n\n" if local else ""
    links = [(import_path, target)] if local else []
    links.extend(replacements)
    prefix = "module bhost\n\ngo 1.22\n" + imports
    if snapshot:
        return _snapshot_binary(main, prefix, links)
    gomod = prefix + "".join(
        f"replace {original} => {json.dumps(Path(replacement).as_posix(), ensure_ascii=False)}\n"
        for original, replacement in links
    )
    key = hashlib.sha256((toolchain + main + gomod + digest).encode()).hexdigest()[:20]
    folder = _CACHE / f"host-{key}"
    exe = folder / ("host.exe" if os.name == "nt" else "host")
    if not exe.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "main.go").write_text(main)
        (folder / "go.mod").write_text(gomod)
        env = {**_env(), "GOWORK": "off"} if replacements else _env()
        done = subprocess.run([_go(), "build", "-o", str(exe), "."], cwd=folder, env=env,
                              capture_output=True, text=True, timeout=600)
        if done.returncode:
            raise BError("E_IMPORT", f"Could not build the Go host for {path}: {done.stderr[-1200:]}")
    return exe


class _GoProcess:
    def __init__(self, exe: Path):
        self.proc = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1)
        self.lock = threading.Lock()

    def call(self, label: str, name: str, args, *, qualified=False):
        from .runtime import BBoundaryError
        with self.lock:
            if self.proc.poll() is not None:
                raise BBoundaryError(f"Go host for {label} has exited")
            try:
                method = f"{label}:{name}" if qualified else name
                self.proc.stdin.write(json.dumps({"fn": method, "args": list(args)}, allow_nan=False) + "\n")
                self.proc.stdin.flush()
                line = self.proc.stdout.readline()
                # encoding/json emits a negative floating zero as -0.
                # Preserve the sign without rounding large integer results.
                reply = json.loads(line, parse_int=lambda raw: -0.0 if raw == "-0" else int(raw))
            except (OSError, ValueError, TypeError) as exc:
                raise BBoundaryError(f"Go bridge failed: {exc}") from exc
        if not reply.get("ok"):
            from .runtime import ForeignError
            raise ForeignError(f"Go {label}.{name}: {reply.get('error')}")
        return reply.get("value")


class GoModule:
    def __init__(self, path: str):
        self._path = path
        self._process: _GoProcess | None = None

    @property
    def outputs(self):
        return _GoView(self, "outputs")

    @property
    def nullable(self):
        return _GoView(self, "nullable")

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)

        def invoke(*args):
            if self._process is None:
                self._process = _GoProcess(host(self._path))
            return self._process.call(self._path, name, args)
        return invoke


class _GoView:
    """Share the package session with ordinary calls, including Go globals."""
    def __init__(self, module: GoModule, view: str):
        self._module = module
        self._view = view

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._module, self._view + "." + name)


def go_module(path: str) -> GoModule:
    return GoModule(path)
