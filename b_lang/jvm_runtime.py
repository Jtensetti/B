"""Load selected JARs in one JVM, with a separate Java loader per provider."""
from functools import lru_cache
import math
import os
from pathlib import Path
import re
import struct
import sys
from threading import RLock


_lock = RLock()
_BOXES = {"byte": "JByte", "short": "JShort", "int": "JInt", "long": "JLong", "float": "JFloat", "double": "JDouble",
          "boolean": "JBoolean", "String": "JString", "char": "JChar"}
_REFERENCE_INTS = {"Byte": "byte", "Short": "short", "Integer": "int", "Long": "long", "Character": "char"}
_PRIMITIVE_OPTIONS = {"OptionalInt": ("int", "getAsInt"), "OptionalLong": ("long", "getAsLong"),
                      "OptionalDouble": ("double", "getAsDouble")}
_REFERENCE_TYPES = {**{name: "java.lang." + name for name in _REFERENCE_INTS},
                    **{name: "java.util." + name for name in _PRIMITIVE_OPTIONS},
                    "Boolean": "java.lang.Boolean", "Float": "java.lang.Float", "Double": "java.lang.Double",
                    "BigInteger": "java.math.BigInteger", "BigDecimal": "java.math.BigDecimal",
                    "UUID": "java.util.UUID", "Duration": "java.time.Duration", "Instant": "java.time.Instant",
                    "CharSequence": "java.lang.CharSequence"}
_UUID_ARRAYS = {"UUID[]": False, "UUID?[]": True}
_CHAR_SEQUENCE_ARRAYS = {"CharSequence[]": False, "CharSequence?[]": True}
_UUID_TEXT = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
_LIMITS = {"byte": 1 << 7, "short": 1 << 15, "int": 1 << 31, "long": 1 << 63, "char": 1 << 16}
_RESULTS = {"float": float, "double": float, "boolean": bool, "String": str,
            **dict.fromkeys((*_LIMITS, *_REFERENCE_INTS), int)}
_ARRAYS = {"byte[]": "JByte", "short[]": "JShort", "int[]": "JInt", "long[]": "JLong",
           "float[]": "JFloat", "double[]": "JDouble", "char[]": "JChar",
           "boolean[]": "JBoolean", "String[]": "JString"}
_BOXED_FLOAT_ARRAYS = {kind + suffix + "[]": (kind, bool(suffix))
                       for kind in ("Float", "Double") for suffix in ("", "?")}


@lru_cache(maxsize=None)
def _loader(origin, module, jars):
    import jpype as j
    frozen = getattr(sys, "frozen", False)
    root = Path(sys.executable).resolve().parent.parent / "jvm" if frozen else None
    if frozen:
        home = root / "runtime"
        if not j.isJVMStarted():
            for variable in ("JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS"):
                if os.environ.get(variable):
                    raise RuntimeError(f"Unset {variable} before running a pinned JVM Hive")
            j.startJVM(str(home / "lib/server/libjvm.so"), classpath=[], convertStrings=False)
        actual = j.JClass("java.lang.System").getProperty("java.home")
        if Path(str(actual)).resolve() != home.resolve():
            raise RuntimeError("The active JVM does not match the Hive runtime")
        directory = root / "providers" / module
    else:
        if not j.isJVMStarted():
            j.startJVM(classpath=[], convertStrings=False)
        directory = Path(origin).parent / "jvm_assets"
    paths = tuple((directory / name).resolve(strict=True) for name in jars)
    return j, _jar_loader(j, paths), paths


def _jar_loader(j, paths):
    file = j.JClass("java.io.File")
    urls = [file(str(path)).toURI().toURL() for path in paths]
    parent = j.JClass("java.lang.ClassLoader").getPlatformClassLoader()
    return j.JClass("java.net.URLClassLoader")(urls, parent)


@lru_cache(maxsize=None)
def _method(origin, module, jars, cls, name, args, result):
    j, loader, paths = _loader(origin, module, jars)
    return _resolve_method(j, loader, paths, cls, name, args, result)


def _java_type(j, kind):
    if kind in _BOXED_FLOAT_ARRAYS:
        return j.JArray(j.JClass(_REFERENCE_TYPES[_BOXED_FLOAT_ARRAYS[kind][0]]))
    if kind in _UUID_ARRAYS:
        return j.JArray(j.JClass(_REFERENCE_TYPES["UUID"]))
    if kind in _CHAR_SEQUENCE_ARRAYS:
        return j.JArray(j.JClass(_REFERENCE_TYPES["CharSequence"]))
    if kind in ("BigInteger[]", "BigDecimal[]"):
        return j.JArray(j.JClass(_REFERENCE_TYPES[kind[:-2]]))
    if kind in _ARRAYS:
        return j.JArray(getattr(j, _ARRAYS[kind]))
    if kind in _REFERENCE_TYPES:
        return j.JClass(_REFERENCE_TYPES[kind])
    return getattr(j, _BOXES[kind])


def _resolve_method(j, loader, paths, cls, name, args, result):
    types = tuple(_java_type(j, t.removesuffix("?")) for t in args)
    clazz = j.JClass("java.lang.Class").forName(cls, False, loader)
    method = clazz.getMethod(name, *(t.class_ for t in types))
    modifier = j.JClass("java.lang.reflect.Modifier")
    if not modifier.isStatic(method.getModifiers()) or method.getReturnType() != _java_type(j, result.removesuffix("?")).class_:
        raise RuntimeError(f"Expected exact public static JVM signature for {cls}.{name}")
    source = method.getDeclaringClass().getProtectionDomain().getCodeSource()
    if source is None or source.getLocation().getProtocol() != "file":
        raise RuntimeError(f"JVM method is not defined by a pinned JAR: {cls}.{name}")
    origin_file = j.JClass("java.io.File")(source.getLocation().toURI()).getCanonicalPath()
    if Path(str(origin_file)) not in paths:
        raise RuntimeError(f"JVM method is not defined by a pinned JAR: {cls}.{name}")
    return method, types


def verify_signatures(paths, declarations):
    """Resolve signatures from these JARs without calling or initializing their classes."""
    try:
        import jpype as j
    except ImportError as error:
        raise RuntimeError("Install b-language[jvm] to verify Java signatures") from error
    with _lock:
        try:
            if not j.isJVMStarted():
                j.startJVM(classpath=[], convertStrings=False)
        except Exception as error:
            raise RuntimeError(f"Could not start the Java runtime for signature verification: {error}") from error
        resolved = tuple(path.resolve(strict=True) for path in paths)
        loader = _jar_loader(j, resolved)
        try:
            for alias, cls, name, args, result in declarations:
                try:
                    _resolve_method(j, loader, resolved, cls, name, args, result)
                except Exception as error:
                    signature = f"{cls}.{name}({', '.join(args)}) -> {result}"
                    raise RuntimeError(f"{alias}: no matching public static JVM method for {signature}: {error}") from error
        finally:
            loader.close()


def _box_big_integer(j, java_type, value):
    # Both types agree on signed big-endian two's complement without a
    # decimal conversion limit, for both scalars and arrays.
    raw = value.to_bytes((value.bit_length() + 8) // 8, "big", signed=True)
    return java_type(j.JArray(j.JByte)(raw))


def _unbox_big_integer(value):
    return int.from_bytes(bytes(int(item) & 255 for item in value.toByteArray()), "big", signed=True)


def _invoke(j, method, boxed, context_loader):
    if not context_loader:
        return method.invoke(None, *boxed)
    thread = j.JClass("java.lang.Thread").currentThread()
    previous = thread.getContextClassLoader()
    thread.setContextClassLoader(method.getDeclaringClass().getClassLoader())
    try:
        return method.invoke(None, *boxed)
    finally:
        thread.setContextClassLoader(previous)


def _fits_integer(kind, value):
    limit = _LIMITS[kind]
    # Java char is an unsigned UTF-16 code unit, not a Unicode code point.
    lower = 0 if kind == "char" else -limit
    return type(value) is int and lower <= value < limit


def _as_java_float(value, location):
    if type(value) is not float or not math.isfinite(value):
        raise ValueError(f"{location} requires a finite Bee Float")
    try:
        # Apply Java's binary32 narrowing once, including subnormals and -0.
        narrowed = struct.unpack(">f", struct.pack(">f", value))[0]
    except (OverflowError, struct.error) as error:
        raise ValueError(f"{location} does not fit a finite Java float") from error
    if not math.isfinite(narrowed):
        raise ValueError(f"{location} does not fit a finite Java float")
    return narrowed


def _char_sequence_text(value):
    text = value.toString()
    if text is None:
        raise ValueError("Java CharSequence.toString() returned null")
    return str(text)


def call(origin, module, jars, cls, name, args, result, values, *, context_loader=False):
    converted = []
    reference_args = False
    for kind, value in zip(args, values, strict=True):
        if kind in _PRIMITIVE_OPTIONS:
            reference_args = True
            primitive, _ = _PRIMITIVE_OPTIONS[kind]
            if value is not None:
                if primitive == "double":
                    if type(value) is not float or not math.isfinite(value):
                        raise ValueError("Java OptionalDouble argument requires a finite Bee Float")
                elif not _fits_integer(primitive, value):
                    raise ValueError(f"JVM argument does not fit Java {kind} ({primitive})")
            converted.append(value)
            continue
        if kind.endswith("?"):
            reference_args = True
            if value is None:
                converted.append(None)
                continue
            kind = kind[:-1]
            if kind == "String" and type(value) is not str:
                raise ValueError("Java String requires Bee Text")
        if kind in _REFERENCE_TYPES:
            reference_args = True
            if value is None:
                raise ValueError(f"Null is not a Bee {kind} argument")
            if kind in _REFERENCE_INTS:
                if not _fits_integer(_REFERENCE_INTS[kind], value):
                    raise ValueError(f"JVM argument does not fit Java {kind}")
            elif kind == "BigInteger" and type(value) is not int:
                raise ValueError("Java BigInteger requires a Bee Int")
            elif kind == "CharSequence" and type(value) is not str:
                raise ValueError("Java CharSequence requires Bee Text")
            elif kind == "BigDecimal" and type(value) is not str:
                raise ValueError("Java BigDecimal requires Bee Text")
            elif kind in ("Duration", "Instant") and type(value) is not str:
                raise ValueError(f"Java {kind} requires ISO-8601 Bee Text")
            elif kind == "UUID" and (type(value) is not str or not _UUID_TEXT.fullmatch(value)):
                raise ValueError("Java UUID requires canonical 8-4-4-4-12 hexadecimal Bee Text")
            elif kind == "Boolean" and type(value) is not bool:
                raise ValueError("Java Boolean requires a Bee Bool")
            elif kind == "Float":
                value = _as_java_float(value, "Java Float")
            elif kind == "Double" and (type(value) is not float or not math.isfinite(value)):
                raise ValueError("Java Double requires a finite Bee Float")
            converted.append(value)
            continue
        if kind in _LIMITS and not _fits_integer(kind, value):
            raise ValueError(f"JVM argument does not fit Java {kind}")
        if kind == "float":
            value = _as_java_float(value, "Java float")
        if kind == "byte[]":
            if not isinstance(value, list) or any(type(x) is not int or not 0 <= x <= 255 for x in value):
                raise ValueError("JVM byte[] expects a List[Int] with values from 0 to 255")
            value = [x if x < 128 else x - 256 for x in value]
        elif kind == "float[]":
            if not isinstance(value, list):
                raise ValueError("JVM float[] expects a List[Float]")
            value = [_as_java_float(item, f"Java float[] argument at index {index}")
                     for index, item in enumerate(value)]
        elif kind == "double[]":
            if not isinstance(value, list):
                raise ValueError("JVM double[] expects a List[Float]")
            for index, item in enumerate(value):
                if type(item) is not float or not math.isfinite(item):
                    raise ValueError(f"Java double[] argument needs a finite Float at index {index}")
        elif kind in _BOXED_FLOAT_ARRAYS:
            reference_args = True
            component, nullable = _BOXED_FLOAT_ARRAYS[kind]
            if not isinstance(value, list):
                raise ValueError(f"JVM {kind} expects a Bee List")
            items = []
            for index, item in enumerate(value):
                if item is None and nullable:
                    items.append(None)
                elif component == "Float":
                    items.append(_as_java_float(item, f"Java {kind} argument at index {index}"))
                elif type(item) is float and math.isfinite(item):
                    items.append(item)
                else:
                    raise ValueError(f"Java {kind} argument needs a finite Float at index {index}")
            value = items
        elif kind in _CHAR_SEQUENCE_ARRAYS:
            reference_args = True
            if not isinstance(value, list):
                raise ValueError(f"JVM {kind} expects a Bee List")
            for index, item in enumerate(value):
                if item is None and _CHAR_SEQUENCE_ARRAYS[kind]:
                    continue
                if type(item) is not str:
                    raise ValueError(f"Java {kind} requires Bee Text at index {index}")
        elif kind in _UUID_ARRAYS:
            reference_args = True
            if not isinstance(value, list):
                raise ValueError(f"JVM {kind} expects a Bee List")
            for index, item in enumerate(value):
                if item is None and _UUID_ARRAYS[kind]:
                    continue
                if type(item) is not str or not _UUID_TEXT.fullmatch(item):
                    raise ValueError(f"Java {kind} requires canonical UUID text at index {index}")
        elif kind == "BigInteger[]":
            reference_args = True
            if not isinstance(value, list):
                raise ValueError("JVM BigInteger[] expects a List[Int]")
            for index, item in enumerate(value):
                if type(item) is not int:
                    raise ValueError(f"Java BigInteger[] requires a Bee Int at index {index}")
        elif kind == "BigDecimal[]":
            reference_args = True
            if not isinstance(value, list):
                raise ValueError("JVM BigDecimal[] expects a List[Text]")
            for index, item in enumerate(value):
                if type(item) is not str:
                    raise ValueError(f"Java BigDecimal[] requires Bee Text at index {index}")
        elif kind in ("boolean[]", "String[]"):
            kind_name = "Bool" if kind == "boolean[]" else "Text"
            expected = _RESULTS[kind[:-2]]
            if not isinstance(value, list) or any(type(item) is not expected for item in value):
                raise ValueError(f"JVM {kind} expects a List[{kind_name}]")
        elif kind in _ARRAYS:
            item_kind = kind[:-2]
            if not isinstance(value, list):
                raise ValueError(f"JVM {kind} expects a List[Int]")
            for index, item in enumerate(value):
                if not _fits_integer(item_kind, item):
                    raise ValueError(f"Value at index {index} does not fit Java {kind} element")
        converted.append(value)
    with _lock:
        method, types = _method(origin, module, jars, cls, name, args, result)
    import jpype as j
    if reference_args or "String[]" in args:
        # Keep a null or a reference array as a single argument, rather than
        # treating it as Method.invoke's entire Object... argument vector.
        def box(kind, t, value):
            if kind in _PRIMITIVE_OPTIONS:
                primitive, _ = _PRIMITIVE_OPTIONS[kind]
                return t.empty() if value is None else t.of(getattr(j, _BOXES[primitive])(value))
            if value is None:
                return j.JObject(None, t)
            kind = kind.removesuffix("?")
            if kind == "CharSequence":
                return j.JString(value)
            if kind in _CHAR_SEQUENCE_ARRAYS:
                return t([None if item is None else j.JString(item) for item in value])
            if kind == "BigInteger":
                return _box_big_integer(j, t, value)
            if kind == "BigDecimal":
                return t(j.JString(value))
            if kind == "UUID":
                return t.fromString(j.JString(value))
            if kind in ("Duration", "Instant"):
                try:
                    return t.parse(j.JString(value))
                except j.JClass("java.time.format.DateTimeParseException") as error:
                    raise ValueError(f"Invalid ISO-8601 Java {kind}") from error
            if kind in _BOXED_FLOAT_ARRAYS:
                component = _BOXED_FLOAT_ARRAYS[kind][0]
                java = j.JClass(_REFERENCE_TYPES[component])
                cast = j.JFloat if component == "Float" else j.JDouble
                return t([None if item is None else java.valueOf(cast(item)) for item in value])
            if kind in _UUID_ARRAYS:
                component = j.JClass(_REFERENCE_TYPES["UUID"])
                return t([None if item is None else component.fromString(j.JString(item)) for item in value])
            if kind == "BigInteger[]":
                component = j.JClass(_REFERENCE_TYPES["BigInteger"])
                return t([_box_big_integer(j, component, item) for item in value])
            if kind == "BigDecimal[]":
                component = j.JClass(_REFERENCE_TYPES["BigDecimal"])
                number_error = j.JClass("java.lang.NumberFormatException")
                items = []
                for index, item in enumerate(value):
                    try:
                        items.append(component(j.JString(item)))
                    except number_error as error:
                        raise ValueError(f"Invalid Java BigDecimal at index {index}") from error
                return t(items)
            return t(value)

        boxed = tuple(box(k, t, v) for k, t, v in zip(args, types, converted, strict=True))
        invocation_args = (j.JArray(j.JObject)(boxed),)
    else:
        invocation_args = tuple(t(v) for t, v in zip(types, converted, strict=True))
    value = _invoke(j, method, invocation_args, context_loader)
    if value is None:
        if result.endswith("?"):
            return None
        raise ValueError(f"Null is not a Bee {result} value")
    result = result.removesuffix("?")
    if result in _PRIMITIVE_OPTIONS:
        if not value.isPresent():
            return None
        primitive, accessor = _PRIMITIVE_OPTIONS[result]
        present = getattr(value, accessor)()
        if primitive == "double":
            observed = float(present)
            if not math.isfinite(observed):
                raise ValueError("Java OptionalDouble result is not a finite Float")
            return observed
        return int(present)
    if result == "byte[]":
        return [int(x) & 255 for x in value]
    if result == "CharSequence":
        return _char_sequence_text(value)
    if result in _CHAR_SEQUENCE_ARRAYS:
        items = []
        for index, item in enumerate(value):
            if item is None:
                if not _CHAR_SEQUENCE_ARRAYS[result]:
                    raise ValueError(f"Null is not a Bee Text element at index {index}")
                items.append(None)
            else:
                items.append(_char_sequence_text(item))
        return items
    if result == "String[]":
        items = []
        for index, item in enumerate(value):
            if item is None:
                raise ValueError(f"Null is not a Bee Text element at index {index}")
            items.append(str(item))
        return items
    if result in _BOXED_FLOAT_ARRAYS:
        component, nullable = _BOXED_FLOAT_ARRAYS[result]
        items = []
        for index, item in enumerate(value):
            if item is None:
                if not nullable:
                    raise ValueError(f"Null is not a Bee Float element at index {index}")
                items.append(None)
                continue
            observed = float(item.floatValue() if component == "Float" else item.doubleValue())
            if not math.isfinite(observed):
                raise ValueError(f"Java {result} result is not a finite Float at index {index}")
            items.append(observed)
        return items
    if result in ("float[]", "double[]"):
        floats = [float(item) for item in value]
        for index, item in enumerate(floats):
            if not math.isfinite(item):
                raise ValueError(f"Java {result} result is not a finite Float at index {index}")
        return floats
    if result in _ARRAYS:
        cast = _RESULTS[result[:-2]]
        return [cast(item) for item in value]
    if result == "BigInteger":
        return _unbox_big_integer(value)
    if result == "BigDecimal":
        # Java's canonical representation round-trips both the value and scale.
        return str(value.toString())
    if result in ("UUID", "Duration", "Instant"):
        return str(value.toString())
    if result in _UUID_ARRAYS:
        items = []
        for index, item in enumerate(value):
            if item is None:
                if not _UUID_ARRAYS[result]:
                    raise ValueError(f"Null is not a Bee UUID element at index {index}")
                items.append(None)
            else:
                items.append(str(item.toString()))
        return items
    if result == "BigInteger[]":
        items = []
        for index, item in enumerate(value):
            if item is None:
                raise ValueError(f"Null is not a Bee Int element at index {index}")
            items.append(_unbox_big_integer(item))
        return items
    if result == "BigDecimal[]":
        items = []
        for index, item in enumerate(value):
            if item is None:
                raise ValueError(f"Null is not a Bee Text element at index {index}")
            items.append(str(item.toString()))
        return items
    if result == "Character":
        return int(value.charValue())
    if result == "Boolean":
        return bool(value.booleanValue())
    if result in ("float", "Float"):
        observed = float(value.floatValue()) if result == "Float" else float(value)
        if not math.isfinite(observed):
            raise ValueError(f"Java {result} result is not a finite Float")
        return observed
    if result == "Double":
        observed = float(value.doubleValue())
        if not math.isfinite(observed):
            raise ValueError("Java Double result is not a finite Float")
        return observed
    return _RESULTS[result](value)
