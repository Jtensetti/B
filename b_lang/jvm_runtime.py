"""Load selected JARs in one JVM, with a separate Java loader per provider."""
from functools import lru_cache
import os
from pathlib import Path
import sys
from threading import RLock


_lock = RLock()
_BOXES = {"int": "JInt", "long": "JLong", "double": "JDouble",
          "boolean": "JBoolean", "String": "JString"}
_RESULTS = {"int": int, "long": int, "double": float, "boolean": bool, "String": str}
_LIMITS = {"int": 1 << 31, "long": 1 << 63}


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
    file = j.JClass("java.io.File")
    urls = [file(str(path)).toURI().toURL() for path in paths]
    parent = j.JClass("java.lang.ClassLoader").getPlatformClassLoader()
    return j, j.JClass("java.net.URLClassLoader")(urls, parent), paths


@lru_cache(maxsize=None)
def _method(origin, module, jars, cls, name, args, result):
    j, loader, paths = _loader(origin, module, jars)
    types = tuple(getattr(j, _BOXES[t]) for t in args)
    clazz = j.JClass("java.lang.Class").forName(cls, False, loader)
    method = clazz.getMethod(name, *(t.class_ for t in types))
    modifier = j.JClass("java.lang.reflect.Modifier")
    if not modifier.isStatic(method.getModifiers()) or method.getReturnType() != getattr(j, _BOXES[result]).class_:
        raise RuntimeError(f"Expected exact public static JVM signature for {cls}.{name}")
    source = method.getDeclaringClass().getProtectionDomain().getCodeSource()
    if source is None or source.getLocation().getProtocol() != "file":
        raise RuntimeError(f"JVM method is not defined by a pinned JAR: {cls}.{name}")
    origin_file = j.JClass("java.io.File")(source.getLocation().toURI()).getCanonicalPath()
    if Path(str(origin_file)) not in paths:
        raise RuntimeError(f"JVM method is not defined by a pinned JAR: {cls}.{name}")
    return method, types


def call(origin, module, jars, cls, name, args, result, values):
    for kind, value in zip(args, values, strict=True):
        if kind in _LIMITS and (type(value) is not int or not -_LIMITS[kind] <= value < _LIMITS[kind]):
            raise ValueError(f"JVM argument does not fit Java {kind}")
    with _lock:
        method, types = _method(origin, module, jars, cls, name, args, result)
    value = method.invoke(None, *(t(v) for t, v in zip(types, values, strict=True)))
    if value is None:
        raise ValueError(f"Null is not a Bee {result} value")
    return _RESULTS[result](value)
