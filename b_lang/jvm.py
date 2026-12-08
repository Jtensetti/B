"""Generate typed Bee providers for explicitly selected Java methods."""
from __future__ import annotations

import builtins
import json
from pathlib import Path
import re
import shutil
import tomllib
from zipfile import BadZipFile, ZipFile

from .cabi import _identifier, _RESERVED_PACKAGES
from .types import BError


_TYPES = {"Duration": "str", "Instant": "str", "byte": "int", "short": "int", "int": "int", "long": "int",
          "char": "int", "char[]": "list[int]",
          "float": "float", "double": "float", "boolean": "bool", "String": "str", "BigDecimal": "str", "UUID": "str",
          "byte[]": "list[int]", "short[]": "list[int]", "int[]": "list[int]", "long[]": "list[int]",
          "float[]": "list[float]", "double[]": "list[float]",
          "boolean[]": "list[bool]", "String[]": "list[str]", "BigInteger[]": "list[int]", "BigDecimal[]": "list[str]"}
_BOXED_FLOAT_ARRAY_TYPES = {
    f"{kind}{element}[]{container}": "list[" + ("float | None" if element else "float") + "]" + (" | None" if container else "")
    for kind in ("Float", "Double") for element in ("", "?") for container in ("", "?")
}
_UUID_ARRAY_TYPES = {
    f"UUID{element}[]{container}": "list[" + ("str | None" if element else "str") + "]" + (" | None" if container else "")
    for element in ("", "?") for container in ("", "?")
}
_CHAR_SEQUENCE_TYPES = {
    "CharSequence": "str", "CharSequence?": "str | None",
    **{f"CharSequence{element}[]{container}": "list[" + ("str | None" if element else "str")
       + "]" + (" | None" if container else "")
       for element in ("", "?") for container in ("", "?")},
}
_PRIMITIVE_OPTIONS = {"OptionalInt": "int | None", "OptionalLong": "int | None",
                      "OptionalDouble": "float | None"}
_RETURN_TYPES = {**_TYPES, **_BOXED_FLOAT_ARRAY_TYPES, **_UUID_ARRAY_TYPES, **_CHAR_SEQUENCE_TYPES, **_PRIMITIVE_OPTIONS, "String?": "str | None", "Duration?": "str | None", "Instant?": "str | None", "BigDecimal?": "str | None", "UUID?": "str | None", "BigDecimal[]?": "list[str] | None", "byte[]?": "list[int] | None", "char[]?": "list[int] | None", "float[]?": "list[float] | None", "BigInteger[]?": "list[int] | None",
                 **{name + suffix: "int | None" if suffix else "int"
                    for name in ("Byte", "Short", "Integer", "Long", "Character", "BigInteger") for suffix in ("", "?")},
                 "Boolean": "bool", "Float": "float", "Double": "float", "Boolean?": "bool | None", "Float?": "float | None", "Double?": "float | None"}
_ARG_TYPES = {**_TYPES, **_BOXED_FLOAT_ARRAY_TYPES, **_UUID_ARRAY_TYPES, **_CHAR_SEQUENCE_TYPES, **_PRIMITIVE_OPTIONS, "String?": "str | None", "Duration?": "str | None", "Instant?": "str | None", "BigDecimal?": "str | None", "UUID?": "str | None", "BigDecimal[]?": "list[str] | None", "byte[]?": "list[int] | None", "char[]?": "list[int] | None", "float[]?": "list[float] | None", "BigInteger[]?": "list[int] | None",
              **{name + suffix: _RETURN_TYPES[name + suffix]
                           for name in ("Byte", "Short", "Integer", "Long", "Character", "BigInteger", "Boolean", "Float", "Double") for suffix in ("", "?")}}
_CLASS = re.compile(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+", re.ASCII)


def _error(message):
    return BError("E_JVM", message)


def _asset(root, name, suffix=None):
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name)
            or (suffix is not None and Path(name).suffix != suffix)):
        raise _error(f"Expected a local {suffix or 'license'} filename, got {name!r}")
    path = root / name
    if path.is_symlink() or not path.is_file():
        raise _error(f"Expected a regular file: {path}")
    return path


def _jar(root, name):
    path = _asset(root, name, ".jar")
    try:
        with ZipFile(path) as jar:
            for info in jar.infolist():
                if info.filename.upper() == "META-INF/MANIFEST.MF":
                    if info.file_size > 1 << 20:
                        raise _error(f"JAR manifest too large: {name}")
                    raw = jar.read(info)
                    if re.search(rb"(?im)^Class-Path\s*:", raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")):
                        raise _error(f"Declare JAR dependencies explicitly instead of Class-Path: {name}")
    except (BadZipFile, OSError, ValueError) as exc:
        raise _error(f"Could not inspect JAR {name}: {exc}") from exc
    return path


def generate(manifest: Path, output: Path, *, verify: bool = False):
    if not _identifier(output.name) or output.name in _RESERVED_PACKAGES or output.name == "jpype":
        raise _error(f"Expected a new provider package name, got {output.name!r}")
    config = tomllib.loads(manifest.read_text(encoding="utf-8"))
    if not {"jars", "functions"} <= set(config) <= {"jars", "functions", "licenses"}:
        raise _error("Expected jars, optional licenses, and [functions.NAME] tables")
    jars = config["jars"]
    licenses = config.get("licenses", [])
    if not isinstance(jars, list) or not jars or not isinstance(licenses, list):
        raise _error("Declare at least one JAR and list the license filenames separately")
    paths = [_jar(manifest.parent, name) for name in jars]
    paths += [_asset(manifest.parent, name) for name in licenses]
    if len({path.name.casefold() for path in paths}) != len(paths):
        raise _error("Duplicate JVM asset filename")
    functions = config["functions"]
    if not isinstance(functions, dict) or not functions:
        raise _error("Declare at least one public static method")
    lines = ["# Generated by b bind-jvm.", "from ._runtime import call as _call", ""]
    declarations = []
    for alias, spec in sorted(functions.items()):
        if (not _identifier(alias) or alias in vars(builtins) or not isinstance(spec, dict)
                or not {"class", "method", "args", "returns"} <= set(spec)
                <= {"class", "method", "args", "returns", "context_loader"}):
            raise _error(f"Invalid method declaration: {alias!r}")
        context_loader = spec.get("context_loader", False)
        if type(context_loader) is not bool:
            raise _error(f"context_loader must be a Boolean for {alias!r}")
        cls, method, args, result = (spec[key] for key in ("class", "method", "args", "returns"))
        if (not isinstance(cls, str) or not _CLASS.fullmatch(cls) or not isinstance(method, str)
                or not _identifier(method) or not isinstance(args, list) or len(args) > 16
                or not all(isinstance(t, str) and t in _ARG_TYPES for t in args)
                or not isinstance(result, str) or result not in _RETURN_TYPES):
            raise _error(f"Unsupported JVM class or signature: {alias!r}")
        declarations.append((alias, cls, method, tuple(args), result))
        params = ", ".join(f"a{i}: {_ARG_TYPES[t]}" for i, t in enumerate(args))
        values = "".join(f"a{i}, " for i in range(len(args)))
        mode = ", context_loader=True" if context_loader else ""
        lines += [f"def {alias}({params}) -> {_RETURN_TYPES[result]}:",
                  f"    return _call(__file__, __name__, {tuple(jars)!r}, {cls!r}, {method!r}, {tuple(args)!r}, {result!r}, ({values}){mode})", ""]
    output.mkdir()
    try:
        shutil.copyfile(Path(__file__).with_name("jvm_runtime.py"), output / "_runtime.py")
        assets = output / "jvm_assets"
        assets.mkdir()
        for path in paths:
            shutil.copyfile(path, assets / path.name)
        if verify:
            from .jvm_runtime import verify_signatures
            try:
                verify_signatures([assets / name for name in jars], declarations)
            except Exception as error:
                raise _error(str(error)) from error
        (output / "__init__.py").write_text("\n".join(lines), encoding="utf-8")
        (output / "_bee_jvm.json").write_text(json.dumps({"jars": jars, "licenses": licenses}) + "\n", encoding="utf-8")
    except (OSError, BError):
        shutil.rmtree(output)
        raise
