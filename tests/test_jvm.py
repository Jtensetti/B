import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from b_lang import jvm, native
from b_lang.types import BError


ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "b_lang.cli"]
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}
MANIFEST = """jars = ["second.jar", "first.jar"]
[functions.twice]
class = "sample.Entry"
method = "twice"
args = ["int"]
returns = "int"
[functions.empty]
class = "sample.Entry"
method = "empty"
args = []
returns = "boolean"
"""
CLIENT = 'use py:sample_lib as j\nprint j.twice(21)\nprint j.empty()\n'


def test_explicit_jar_dependencies_and_annotation(tmp_path):
    with ZipFile(tmp_path / "first.jar", "w") as jar:
        jar.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\nClass-Path: missing.jar\n")
    with ZipFile(tmp_path / "second.jar", "w"):
        pass
    manifest = tmp_path / "provider.toml"
    manifest.write_text(MANIFEST)
    provider = tmp_path / "sample_lib"
    with pytest.raises(BError, match="Declare JAR dependencies explicitly"):
        jvm.generate(manifest, provider)
    assert not provider.exists()
    with ZipFile(tmp_path / "first.jar", "w"):
        pass
    jvm.generate(manifest, provider)
    assert "def twice(a0: int) -> int" in (provider / "__init__.py").read_text()
    source = tmp_path / "client.bee"
    source.write_text(CLIENT.replace("21", '"21"'))
    result = subprocess.run([*CLI, "check", "--strict", "--edition", "0.38", source],
                            cwd=tmp_path, env=ENV, capture_output=True, text=True)
    assert result.returncode and "E_TYPE" in result.stderr


def test_seal_jvm_with_its_runtime_and_transitive_jar(tmp_path):
    pytest.importorskip("jpype")
    pytest.importorskip("PyInstaller")
    if not sys.platform.startswith("linux") or not shutil.which("javac"):
        pytest.skip("fixture requires a Linux JDK")
    project = tmp_path / "project"
    project.mkdir()
    folder = project / "sample"
    folder.mkdir()
    (folder / "Dep.java").write_text(
        "package sample; public class Dep { static int twice(int x) {return 2 * x;} "
        "static byte[] decode(String x) {return java.util.Base64.getDecoder().decode(x);} }")
    (folder / "Entry.java").write_text(
        "package sample; public class Entry { public static int twice(int x) {return Dep.twice(x);} "
        "public static boolean empty() {return false;} "
        "public static byte[] decode(String x) {return Dep.decode(x);} "
        "public static byte[] maybeDecode(String x, boolean has) {return has ? Dep.decode(x) : null;} "
        "public static String maybeName(boolean has) {return has ? \"\" : null;} "
        "public static long[] sortLongs(long[] input) { java.util.Arrays.sort(input); return input; } "
        "public static int[] sortInts(int[] input) { java.util.Arrays.sort(input); return input; } "
        "public static double[] sortDoubles(double[] input) { java.util.Arrays.sort(input); return input; } "
        "public static double[] badDouble() { return new double[]{1.0, Double.POSITIVE_INFINITY}; } "
        "public static boolean[] appendFalse(boolean[] input) { return java.util.Arrays.copyOf(input, input.length + 1); } "
        "public static String[] sortLabels(String[] input) { java.util.Arrays.sort(input); return input; } "
        'public static String[] nullLabel() { return new String[]{"kept", null}; } }')
    subprocess.run(["javac", "sample/Dep.java", "sample/Entry.java"], cwd=project, check=True)
    for jar, name in (("first.jar", "Dep"), ("second.jar", "Entry")):
        path = f"sample/{name}.class"
        with ZipFile(project / jar, "w") as archive:
            archive.write(project / path, path)
    manifest = project / "provider.toml"
    manifest.write_text(MANIFEST + '''
[functions.decode]
class = "sample.Entry"
method = "decode"
args = ["String"]
returns = "byte[]"
[functions.maybe_decode]
class = "sample.Entry"
method = "maybeDecode"
args = ["String", "boolean"]
returns = "byte[]?"
[functions.maybe_name]
class = "sample.Entry"
method = "maybeName"
args = ["boolean"]
returns = "String?"
[functions.sort_longs]
class = "sample.Entry"
method = "sortLongs"
args = ["long[]"]
returns = "long[]"
[functions.sort_ints]
class = "sample.Entry"
method = "sortInts"
args = ["int[]"]
returns = "int[]"
[functions.sort_doubles]
class = "sample.Entry"
method = "sortDoubles"
args = ["double[]"]
returns = "double[]"
[functions.bad_double]
class = "sample.Entry"
method = "badDouble"
args = []
returns = "double[]"
[functions.append_false]
class = "sample.Entry"
method = "appendFalse"
args = ["boolean[]"]
returns = "boolean[]"
[functions.sort_labels]
class = "sample.Entry"
method = "sortLabels"
args = ["String[]"]
returns = "String[]"
[functions.null_label]
class = "sample.Entry"
method = "nullLabel"
args = []
returns = "String[]"
''')
    subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "sample_lib"], cwd=project, env=ENV, check=True)
    client = CLIENT + ('print j.decode("AH+A/w==")\n'
                       'print j.maybe_decode("/w==", true) ?? [99]\n'
                       'print j.maybe_decode("", true) ?? [99]\n'
                       'print j.maybe_decode("", false) ?? [99]\n'
                       'print j.maybe_name(true) ?? "missing"\n'
                       'print j.maybe_name(false) ?? "missing"\n'
                       'print j.sort_longs([9007199254740993, -9223372036854775808, 9223372036854775807])\n'
                       'print j.sort_ints([2147483647, 0, -2147483648])\n'
                       'print j.sort_doubles([2.5, -0.0, 0.0, -3.25])\n'
                       'print j.sort_doubles([])\n'
                       'print j.append_false([true, false])\n'
                       'print j.sort_labels(["Å", "", "Bee"])\n'
                       'print j.sort_labels([])\n')
    (project / "client.bee").write_text(client)
    common = ["--strict", "--edition", "0.38", "client.bee"]
    run = subprocess.check_output([*CLI, "run", *common], cwd=project, env=ENV, text=True)
    assert run == ("42\nFalse\n[0, 127, 128, 255]\n[255]\n[]\n[99]\n\nmissing\n"
                   "[-9223372036854775808, 9007199254740993, 9223372036854775807]\n"
                   "[-2147483648, 0, 2147483647]\n[-3.25, -0.0, 0.0, 2.5]\n[]\n[True, False, False]\n"
                   "['', 'Bee', 'Å']\n[]\n")
    wrong = project / "wrong.bee"
    wrong.write_text('use py:sample_lib as j\nlet bad: Text = j.maybe_name(true)\n')
    rejected = subprocess.run([*CLI, "check", "--strict", "--edition", "0.38", wrong],
                              cwd=project, env=ENV, capture_output=True, text=True)
    assert rejected.returncode and "E_TYPE" in rejected.stderr, rejected.stderr
    for expr, diagnostic in (
        ("j.sort_ints([2147483648])", "Java int[] element"),
        ("j.sort_longs([-9223372036854775809])", "Java long[] element"),
        ("j.sort_longs([1.5])", "E_TYPE"),
        ("j.sort_doubles([true])", "E_TYPE"),
        ("j.bad_double()", "not a finite Float at index 1"),
        ("j.append_false([1])", "E_TYPE"),
        ("j.sort_labels([1])", "E_TYPE"),
        ("j.null_label()", "Null is not a Bee Text element"),
    ):
        wrong.write_text(f'use py:sample_lib as j\nprint {expr}\n')
        rejected = subprocess.run([*CLI, "run", "--strict", "--edition", "0.38", wrong],
                                  cwd=project, env=ENV, capture_output=True, text=True)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected.stderr
    # The Bee client mentions only a Python wrapper, not the Java provider.
    (project / "bridge.py").write_text(
        "from sample_lib import empty as _empty, twice as _twice, decode as _decode\n"
        "from sample_lib import maybe_decode as _maybe_decode, maybe_name as _maybe_name\n"
        "from sample_lib import sort_longs as _sort_longs, sort_ints as _sort_ints\n"
        "from sample_lib import append_false as _append_false, sort_labels as _sort_labels\n"
        "from sample_lib import sort_doubles as _sort_doubles\n"
        "def empty() -> bool: return _empty()\n"
        "def twice(x: int) -> int: return _twice(x)\n"
        "def decode(x: str) -> list[int]: return _decode(x)\n"
        "def maybe_decode(x: str, has: bool) -> list[int] | None: return _maybe_decode(x, has)\n"
        "def maybe_name(has: bool) -> str | None: return _maybe_name(has)\n"
        "def sort_longs(x: list[int]) -> list[int]: return _sort_longs(x)\n"
        "def sort_ints(x: list[int]) -> list[int]: return _sort_ints(x)\n"
        "def append_false(x: list[bool]) -> list[bool]: return _append_false(x)\n"
        "def sort_doubles(x: list[float]) -> list[float]: return _sort_doubles(x)\n"
        "def sort_labels(x: list[str]) -> list[str]: return _sort_labels(x)\n")
    (project / "client.bee").write_text(client.replace("py:sample_lib", "py:bridge"))
    command = [*CLI, "build", "--target", "hive", *common, "-o", str(tmp_path / "app.hive")]
    missing = subprocess.run(command, cwd=project, env=ENV, capture_output=True, text=True)
    assert missing.returncode and "Pass --jvm-runtime" in missing.stderr
    home = Path(shutil.which("javac")).resolve().parent.parent
    runtime = project / "runtime"
    # A JDK installation may symlink into host package-manager directories.
    # This fixture supplies a complete standalone JRE tree explicitly.
    shutil.copytree(home, runtime, ignore=shutil.ignore_patterns("src.zip"), ignore_dangling_symlinks=True)
    subprocess.run([*command, "--jvm-runtime", str(runtime)], cwd=project, env=ENV, check=True)
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    result = subprocess.check_output([str(engine), "run", str(tmp_path / "app.hive")], cwd=tmp_path,
                                     env={"PATH": "", "BPACK_CACHE": str(tmp_path / "cache"),
                                          "JAVA_HOME": str(tmp_path / "absent")}, text=True)
    assert result == run


def _javac():
    javac = shutil.which("javac")
    java = shutil.which("java")
    if javac:
        compiler = [javac]
    elif java and "jdk.compiler@" in subprocess.check_output([java, "--list-modules"], text=True):
        compiler = [java, "com.sun.tools.javac.Main"]
    else:
        pytest.skip("fixture requires the Java compiler module")
    return compiler


def test_bind_jvm_can_verify_signatures_before_publishing(tmp_path):
    pytest.importorskip("jpype")
    compiler = _javac()
    source = tmp_path / "Fee.java"
    source.write_text(
        "package sample; public class Fee {"
        " public static long apply(long x) { return x + 7L; }"
        " public long calculate(long x) { return x; } }",
        encoding="utf-8",
    )
    dormant = tmp_path / "Dormant.java"
    dormant.write_text(
        "package sample; public class Dormant {"
        ' static { if (Boolean.parseBoolean("true")) throw new Error("initialized"); }'
        " public static long probe(long x) { return x; } }",
        encoding="utf-8",
    )
    subprocess.run([*compiler, "-d", tmp_path, source, dormant], cwd=tmp_path, check=True, timeout=30)
    with ZipFile(tmp_path / "provider.jar", "w") as archive:
        for cls in ("Fee", "Dormant"):
            path = f"sample/{cls}.class"
            archive.write(tmp_path / path, path)
    manifest = tmp_path / "provider.toml"
    header = 'jars = ["provider.jar"]\n'
    entry = (
        '[functions.cost]\nclass = "sample.Fee"\nmethod = "apply"\n'
        'args = ["long"]\nreturns = "long"\n'
    )
    manifest.write_text(header + entry + entry.replace("functions.cost", "functions.probe")
                        .replace("sample.Fee", "sample.Dormant").replace('"apply"', '"probe"'))
    output = tmp_path / "verified_fee"
    base = [*CLI, "bind-jvm", manifest, "--verify"]
    verified = subprocess.run([*base, "-o", output], cwd=tmp_path, env=ENV,
                              capture_output=True, text=True, timeout=30)
    assert verified.returncode == 0, verified.stderr
    client = tmp_path / "client.bee"
    client.write_text('use py:verified_fee as fee\nprint fee.cost(35)\n')
    assert subprocess.check_output([*CLI, "run", "--strict", "--edition", "0.38", client],
                                   cwd=tmp_path, env=ENV, text=True, timeout=30) == "42\n"
    bad = [
        (entry.replace('args = ["long"]', 'args = ["int"]'), "sample.Fee.apply(int) -> long"),
        (entry.replace('returns = "long"', 'returns = "int"'), "sample.Fee.apply(long) -> int"),
        (entry.replace('"apply"', '"calculate"'), "sample.Fee.calculate(long) -> long"),
        (entry.replace("sample.Fee", "sample.Missing"), "sample.Missing.apply(long) -> long"),
        (entry.replace("sample.Fee", "java.lang.Math").replace('"apply"', '"abs"'),
         "not defined by a pinned JAR"),
    ]
    failed_output = tmp_path / "failed_fee"
    for declaration, diagnostic in bad:
        manifest.write_text(header + declaration)
        failed = subprocess.run([*base, "-o", failed_output], cwd=tmp_path, env=ENV,
                                capture_output=True, text=True, timeout=30)
        assert failed.returncode == 1 and not failed.stdout, failed
        assert "E_JVM" in failed.stderr and diagnostic in failed.stderr, failed.stderr
        assert "Traceback" not in failed.stderr and not failed_output.exists()


def test_jvm_byte_arrays_preserve_unsigned_bytes(tmp_path):
    pytest.importorskip("jpype")
    compiler = _javac()
    source = tmp_path / "ByteCodec.java"
    source.write_text(
        "package sample; import java.util.Base64; public class ByteCodec {"
        "public static String encode(byte[] b) {return Base64.getEncoder().encodeToString(b);}"
        "public static byte[] decode(String s) {return Base64.getDecoder().decode(s);}"
        "public static byte[] copy(byte[] b) {return b.clone();}"
        "public static byte[] missing() {return null;} }"
    )
    subprocess.run([*compiler, "-d", tmp_path, source], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/ByteCodec.class"
    with ZipFile(tmp_path / "codec.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "provider.toml"
    header = 'jars = ["codec.jar"]\n'
    methods = {
        "encode": ('"byte[]"', "String"), "decode": ('"String"', "byte[]"),
        "copy": ('"byte[]"', "byte[]"), "missing": ("", "byte[]"),
    }
    declarations = header + "".join(
        f'[functions.{name}]\nclass = "sample.ByteCodec"\nmethod = "{name}"\n'
        f'args = [{argument}]\nreturns = "{result}"\n'
        for name, (argument, result) in methods.items()
    )
    manifest.write_text(declarations)
    subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "codec_lib"],
                   cwd=tmp_path, env=ENV, check=True, timeout=30)
    client = tmp_path / "client.bee"
    import_ = "use py:codec_lib as c\n"
    command = [*CLI, "run", "--strict", "--edition", "0.38", client]
    client.write_text(import_ + 'print c.encode([0, 127, 128, 255])\n'
                      'print c.decode("AH+A/w==")\n'
                      'print c.copy(c.decode(""))\nprint c.copy([255])\n')
    observed = subprocess.check_output(command, cwd=tmp_path, env=ENV, text=True, timeout=30)
    assert observed == "AH+A/w==\n[0, 127, 128, 255]\n[]\n[255]\n"
    for expr, diagnostic in (
        ('c.encode("plain text")', "E_TYPE"),
        ('c.encode([true])', "E_TYPE"),
        ("c.encode([256])", "values from 0 to 255"),
        ("c.encode([-1])", "values from 0 to 255"),
        ("c.missing()", "Null is not a Bee byte[] value"),
    ):
        client.write_text(import_ + f"print {expr}\n")
        failed = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert failed.returncode and diagnostic in failed.stderr, failed.stderr
    manifest.write_text(declarations.replace('args = ["byte[]"]', 'args = ["String"]', 1))
    failed = subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "wrong_codec"],
                            cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert failed.returncode and "no matching public static JVM method" in failed.stderr, failed.stderr
    assert not (tmp_path / "wrong_codec").exists()


def test_jvm_boxed_integers_use_exact_return_type_and_preserve_null(tmp_path):
    pytest.importorskip("jpype")
    compiler = _javac()
    source = tmp_path / "Numbers.java"
    source.write_text(
        "package sample; public class Numbers {"
        "public static Integer narrow(boolean has) { return has ? Integer.valueOf(0) : null; }"
        "public static Long wide(boolean has) { return has ? Long.valueOf(9007199254740993L) : null; } }",
        encoding="utf-8",
    )
    subprocess.run([*compiler, "-d", tmp_path, source], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Numbers.class"
    with ZipFile(tmp_path / "numbers.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "provider.toml"
    header = 'jars = ["numbers.jar"]\n'

    def declaration(alias, method, result):
        return (f'[functions.{alias}]\nclass = "sample.Numbers"\nmethod = "{method}"\n'
                f'args = ["boolean"]\nreturns = "{result}"\n')

    manifest.write_text(header + declaration("narrow", "narrow", "Integer?")
                        + declaration("wide", "wide", "Long?")
                        + declaration("required", "narrow", "Integer"))
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "number_library"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    client = tmp_path / "client.bee"
    imported = 'use py:number_library as boxed\n'
    cmd = [*CLI, "run", "--strict", "--edition", "0.38", client]
    client.write_text(imported + """print boxed.narrow(true) ?? -1
print boxed.narrow(false) ?? -1
print boxed.wide(true) ?? -1
print boxed.wide(false) ?? -1
print boxed.required(true)
""")
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == (
        "0\n-1\n9007199254740993\n-1\n0\n"
    )
    client.write_text(imported + "print boxed.required(false)\n")
    failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert failed.returncode and not failed.stdout
    assert "Null is not a Bee Integer value" in failed.stderr, failed.stderr
    manifest.write_text(header + declaration("narrow", "narrow", "int"))
    failed = subprocess.run([*bind, "wrong_return"], cwd=tmp_path, env=ENV,
                            capture_output=True, text=True, timeout=30)
    assert failed.returncode == 1 and not failed.stdout and "E_JVM" in failed.stderr
    assert "sample.Numbers.narrow(boolean) -> int" in failed.stderr
    assert not (tmp_path / "wrong_return").exists()


def test_jvm_boxed_boolean_and_double_have_exact_optional_types(tmp_path):
    pytest.importorskip("jpype")
    compiler = _javac()
    source = tmp_path / "Values.java"
    source.write_text(
        "package sample; public class Values {"
        "public static Boolean flag(int n) { return n < 0 ? null : Boolean.valueOf(n > 0); }"
        "public static Double amount(int n) { return n < 0 ? null : Double.valueOf(n * .5); }"
        "public static Double nonfinite(int n) { return n == 0 ? Double.NaN : Double.POSITIVE_INFINITY; } }",
        encoding="utf-8",
    )
    subprocess.run([*compiler, "-d", tmp_path, source], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Values.class"
    with ZipFile(tmp_path / "values.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "provider.toml"
    header = 'jars = ["values.jar"]\n'

    def declaration(alias, method, result):
        return (f'[functions.{alias}]\nclass = "sample.Values"\nmethod = "{method}"\n'
                f'args = ["int"]\nreturns = "{result}"\n')

    manifest.write_text(header + declaration("flag", "flag", "Boolean?")
                        + declaration("amount", "amount", "Double?")
                        + declaration("nonfinite", "nonfinite", "Double")
                        + declaration("required", "flag", "Boolean"))
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "value_library"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    client = tmp_path / "client.bee"
    imported = 'use py:value_library as jvm\n'
    cmd = [*CLI, "run", "--strict", "--edition", "0.38", client]
    client.write_text(imported + """print jvm.flag(0) ?? true
print jvm.flag(1) ?? false
print jvm.flag(-1) ?? true
print jvm.amount(3) ?? 0.0
print jvm.amount(-1) ?? 8.5
""")
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == (
        "False\nTrue\nTrue\n1.5\n8.5\n"
    )
    for expression, message in (("jvm.required(-1)", "Null is not a Bee Boolean"),
                                ("jvm.nonfinite(0)", "not a finite Float"),
                                ("jvm.nonfinite(1)", "not a finite Float")):
        client.write_text(imported + f"print {expression}\n")
        failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert failed.returncode and not failed.stdout and message in failed.stderr, failed
    for method, result in (("flag", "boolean"), ("amount", "double")):
        manifest.write_text(header + declaration("value", method, result))
        failed = subprocess.run([*bind, "wrong_return"], cwd=tmp_path, env=ENV,
                                capture_output=True, text=True, timeout=30)
        assert failed.returncode == 1 and not failed.stdout
        assert "Expected exact public static JVM signature" in failed.stderr, failed
        assert not (tmp_path / "wrong_return").exists()


def test_jvm_boxed_arguments_preserve_null_and_require_exact_signature(tmp_path):
    pytest.importorskip("jpype")
    compiler = _javac()
    source = tmp_path / "Classify.java"
    source.write_text(
        "package sample; public class Classify {"
        'public static String route(Boolean value) { return value == null ? "missing" : value ? "yes" : "no"; }'
        "public static long exact(Long id, Integer delta) { return id + delta; }"
        "public static double fee(Double amount) { return amount == null ? 3.5 : amount; } }",
        encoding="utf-8",
    )
    subprocess.run([*compiler, "-d", tmp_path, source], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Classify.class"
    with ZipFile(tmp_path / "classify.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "provider.toml"
    header = 'jars = ["classify.jar"]\n'

    def declaration(method, args, result):
        return (f'[functions.{method}]\nclass = "sample.Classify"\nmethod = "{method}"\n'
                f'args = {json.dumps(args)}\nreturns = "{result}"\n')

    manifest.write_text(header + declaration("route", ["Boolean?"], "String")
                        + declaration("exact", ["Long", "Integer"], "long")
                        + declaration("fee", ["Double?"], "double"))
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "classify_library"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    client = tmp_path / "client.bee"
    imported = 'use py:classify_library as java\n'
    cmd = [*CLI, "run", "--strict", "--edition", "0.38", client]
    client.write_text(imported + """print java.route(false)
print java.route(true)
print java.route(none)
print java.exact(9007199254740993, -1)
print java.fee(none)
print java.fee(2.5)
""")
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == (
        "no\nyes\nmissing\n9007199254740992\n3.5\n2.5\n"
    )
    for expression, message in (("java.exact(9223372036854775808, 0)", "does not fit Java Long"),
                                ("java.exact(0, 2147483648)", "does not fit Java Integer")):
        client.write_text(imported + f"print {expression}\n")
        failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert failed.returncode and not failed.stdout and message in failed.stderr, failed
    manifest.write_text(header + declaration("route", ["boolean"], "String"))
    failed = subprocess.run([*bind, "wrong_signature"], cwd=tmp_path, env=ENV,
                            capture_output=True, text=True, timeout=30)
    assert failed.returncode == 1 and not failed.stdout and "route(boolean)" in failed.stderr, failed
    assert not (tmp_path / "wrong_signature").exists()


def test_jvm_optional_string_and_bytes_keep_null_distinct_from_empty(tmp_path):
    pytest.importorskip("jpype")
    compiler = _javac()
    src = tmp_path / "Inputs.java"
    src.write_text(
        "package sample; public class Inputs {"
        'public static String label(String s, int n) { return s == null ? "missing" : s + n; }'
        "public static int weight(byte[] s, int n) {"
        "return s == null ? -1 : s.length == 0 ? 0 : (s[0] & 255) + n; } }",
        encoding="utf-8",
    )
    subprocess.run([*compiler, "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Inputs.class"
    with ZipFile(tmp_path / "inputs.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "provider.toml"
    manifest.write_text('''jars = ["inputs.jar"]
[functions.label]
class = "sample.Inputs"
method = "label"
args = ["String?", "int"]
returns = "String"
[functions.weight]
class = "sample.Inputs"
method = "weight"
args = ["byte[]?", "int"]
returns = "int"
''', encoding="utf-8")
    subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "input_library"],
                   cwd=tmp_path, env=ENV, check=True, timeout=30)
    client = tmp_path / "client.bee"
    imported = 'use py:input_library as payload\n'
    cmd = [*CLI, "run", "--strict", "--edition", "0.38", client]
    client.write_text(imported + '''print payload.label(none, 7)
print payload.label("", 7)
print payload.label("å", 7)
print payload.weight(none, 7)
let empty: List[Int] = []
print payload.weight(empty, 7)
print payload.weight([255], 7)
''', encoding="utf-8")
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == (
        "missing\n7\nå7\n-1\n0\n262\n"
    )
    client.write_text(imported + "print payload.weight([256], 7)\n", encoding="utf-8")
    failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert failed.returncode and not failed.stdout
    assert "values from 0 to 255" in failed.stderr, failed.stderr
    client.write_text(imported + 'print payload.label(1, 7)\n', encoding="utf-8")
    failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert failed.returncode and "E_TYPE" in failed.stderr, failed.stderr


def test_jvm_signed_small_integers_keep_ranges_and_exact_overloads(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "Words.java"
    src.write_text(
        "package sample; public class Words {"
        "public static byte echo(byte x) {return x;}"
        "public static short echo(short x) {return x;}"
        "public static Byte boxedByte(Byte x) {return x;}"
        "public static Short boxedShort(Short x) {return x;}"
        "public static short[] words(short[] x) {return x.clone();}}",
        encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Words.class"
    with ZipFile(tmp_path / "words.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "words.toml"
    declarations = (
        ("octet", "echo", "byte"), ("word", "echo", "short"),
        ("maybe_octet", "boxedByte", "Byte?"), ("maybe_word", "boxedShort", "Short?"),
        ("words", "words", "short[]"),
    )
    manifest.write_text('jars = ["words.jar"]\n' + "".join(
        f'[functions.{alias}]\nclass = "sample.Words"\nmethod = "{method}"\n'
        f'args = ["{kind}"]\nreturns = "{kind}"\n' for alias, method, kind in declarations
    ), encoding="utf-8")
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "words_lib"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "client.bee"
    imported = 'use py:words_lib as words\n'
    cmd = [*CLI, "run", "--strict", "--edition", "0.38", source]
    source.write_text(imported + '''
print words.octet(-128)
print words.word(32767)
print words.maybe_octet(none) ?? 1000
print words.maybe_word(-32768) ?? 1000
print write_typed_json(words.words([-32768, 0, 32767]))
''', encoding="utf-8")
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == (
        "-128\n32767\n1000\n-32768\n[-32768, 0, 32767]\n"
    )
    for expression, error in (
        ("octet(128)", "does not fit Java byte"),
        ("word(-32769)", "does not fit Java short"),
        ("maybe_octet(128)", "does not fit Java Byte"),
        ("maybe_word(32768)", "does not fit Java Short"),
        ("words([0, 32768])", "index 1 does not fit Java short[] element"),
    ):
        source.write_text(imported + f"print words.{expression}\n", encoding="utf-8")
        failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert failed.returncode and not failed.stdout and error in failed.stderr, failed
    manifest.write_text(manifest.read_text().replace('returns = "byte"', 'returns = "short"', 1), encoding="utf-8")
    wrong = subprocess.run([*bind, "wrong_words"], cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert wrong.returncode and "no matching public static JVM method" in wrong.stderr and not (tmp_path / "wrong_words").exists()


def test_jvm_big_integers_keep_all_bits_and_distinguish_none(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "BigValues.java"
    src.write_text(
        "package sample; import java.math.BigInteger; public class BigValues {"
        "public static BigInteger power(BigInteger x, int n) {return x.pow(n);}"
        "public static BigInteger same(BigInteger x) {return x;} }",
        encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/BigValues.class"
    with ZipFile(tmp_path / "numbers.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "numbers.toml"
    manifest.write_text('''
jars = ["numbers.jar"]
[functions.raised]
class = "sample.BigValues"
method = "power"
args = ["BigInteger", "int"]
returns = "BigInteger"
[functions.maybe]
class = "sample.BigValues"
method = "same"
args = ["BigInteger?"]
returns = "BigInteger?"
''', encoding="utf-8")
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "big_values"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "client.bee"
    imported = "use py:big_values as values\n"
    large = -(1 << 200) - 129
    source.write_text(imported + "print values.raised(2, 200)\n"
                      + f"print values.raised({large}, 1)\n"
                      + "print values.maybe(none) ?? 99\nprint values.maybe(0) ?? 99\n"
                      + "print values.maybe(-128) ?? 99\nprint values.maybe(128) ?? 99\n",
                      encoding="utf-8")
    cmd = [*CLI, "run", "--strict", "--edition", "0.38", source]
    expected = f"{1 << 200}\n{large}\n99\n0\n-128\n128\n"
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == expected
    source.write_text(imported + 'print values.raised("2", 200)\n', encoding="utf-8")
    invalid = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, timeout=30)
    assert invalid.returncode and not invalid.stdout and b"E_TYPE" in invalid.stderr


def test_jvm_big_integer_arrays_preserve_wide_values_and_null_container(tmp_path):
    import os
    import shutil
    import sys

    pytest.importorskip("jpype")
    from b_lang import native

    project = tmp_path / "source"
    project.mkdir()
    src = project / "BigArrays.java"
    src.write_text(
        "package sample; import java.math.BigInteger; public class BigArrays {"
        "public static BigInteger[] copy(BigInteger[] a, int n) {return java.util.Arrays.copyOf(a,n);}"
        "public static BigInteger[] same(BigInteger[] a) {return a;} }",
        encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", project, src], cwd=project, check=True, timeout=30)
    relative = "sample/BigArrays.class"
    with ZipFile(project / "arrays.jar", "w") as archive:
        archive.write(project / relative, relative)
    manifest = project / "arrays.toml"
    manifest.write_text('''jars = ["arrays.jar"]
[functions.copy]
class = "sample.BigArrays"
method = "copy"
args = ["BigInteger[]", "int"]
returns = "BigInteger[]"
[functions.maybe]
class = "sample.BigArrays"
method = "same"
args = ["BigInteger[]?"]
returns = "BigInteger[]?"
''', encoding="utf-8")
    subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "big_arrays"],
                   cwd=project, env=ENV, check=True, timeout=30)
    source = project / "invoice.bee"
    imported = "use py:big_arrays as j\n"
    cmd = [*CLI, "run", "--strict", "--edition", "0.38", source]
    for expr, diagnostic in (
        ('j.copy(["wrong"], 1)', "expected List[Int]"),
        ('j.copy([17], 2)', "Null is not a Bee Int element at index 1"),
    ):
        source.write_text(imported + f"print {expr}\n", encoding="utf-8")
        rejected = subprocess.run(cmd, cwd=project, env=ENV, capture_output=True, text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected

    values = [-(1 << 215) + 19, 1 << 200, 0, 127, -128]
    template = (
        imported + f"let values: List[Int] = j.copy({values}, 5)\n"
        + "".join(f"print values[{i}]\n" for i in range(len(values)))
        + "let empty: List[Int] = []\nprint tally(j.maybe(none) ?? [99])\nprint tally(j.maybe(empty) ?? [99])\n"
    )
    expected = "".join(f"{n}\n" for n in values) + "1\n0\n"
    source.write_text(template, encoding="utf-8")
    run = subprocess.run(cmd, cwd=project, env=ENV, capture_output=True, text=True, timeout=30)
    assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
    if sys.platform != "linux" or not shutil.which("go") or not os.environ.get("JAVA_HOME"):
        return
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "arrays.hive"
    runtime = project / "runtime"
    # System JDKs may use links into host package-manager directories.
    shutil.copytree(Path(os.environ["JAVA_HOME"]).resolve(), runtime,
                    ignore=shutil.ignore_patterns("src.zip"), ignore_dangling_symlinks=True)
    subprocess.run([*CLI, "build", source, "--strict", "--edition", "0.38", "--target", "hive",
                    "--jvm-runtime", runtime, "-o", hive],
                   cwd=project, env=ENV, check=True, timeout=180)
    shutil.rmtree(project)
    restored = subprocess.run([native.engine(), "run", hive],
                              cwd=tmp_path, env={"PATH": "", "HOME": str(tmp_path),
                                                 "BPACK_CACHE": str(tmp_path / "cache")},
                              capture_output=True, text=True, timeout=60)
    assert (restored.returncode, restored.stdout, restored.stderr) == (0, expected, ""), restored


def test_jvm_decimal_text_preserves_precision_scale_and_null(tmp_path):
    pytest.importorskip("jpype")
    project = tmp_path / "source"
    project.mkdir()
    src = project / "Ledger.java"
    src.write_text(
        "package sample; import java.math.BigDecimal; public class Ledger {"
        "public static BigDecimal add(BigDecimal a, BigDecimal b) {return a.add(b);}"
        "public static BigDecimal same(BigDecimal x) {return x;}"
        "public static BigDecimal absent() {return null;}"
        "public static BigDecimal[] amounts(BigDecimal[] xs, BigDecimal tax) {"
        "return java.util.Arrays.stream(xs).map(x -> x.add(tax)).toArray(BigDecimal[]::new);}"
        "public static BigDecimal[] copy(BigDecimal[] xs, int n) {return java.util.Arrays.copyOf(xs,n);}"
        "public static BigDecimal[] maybeAmounts(BigDecimal[] xs) {return xs;} }", encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", project, src], cwd=project, check=True, timeout=30)
    relative = "sample/Ledger.class"
    with ZipFile(project / "ledger.jar", "w") as archive:
        archive.write(project / relative, relative)
    manifest = project / "ledger.toml"
    manifest.write_text('''jars = ["ledger.jar"]
[functions.add]
class = "sample.Ledger"
method = "add"
args = ["BigDecimal", "BigDecimal"]
returns = "BigDecimal"
[functions.maybe]
class = "sample.Ledger"
method = "same"
args = ["BigDecimal?"]
returns = "BigDecimal?"
[functions.absent]
class = "sample.Ledger"
method = "absent"
args = []
returns = "BigDecimal"
[functions.amounts]
class = "sample.Ledger"
method = "amounts"
args = ["BigDecimal[]", "BigDecimal"]
returns = "BigDecimal[]"
[functions.copy]
class = "sample.Ledger"
method = "copy"
args = ["BigDecimal[]", "int"]
returns = "BigDecimal[]"
[functions.maybe_amounts]
class = "sample.Ledger"
method = "maybeAmounts"
args = ["BigDecimal[]?"]
returns = "BigDecimal[]?"
''', encoding="utf-8")
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "decimal_ledger"], cwd=project, env=ENV, check=True, timeout=30)
    source = project / "invoice.bee"
    imported = "use py:decimal_ledger as ledger\n"
    command = [*CLI, "run", "--strict", "--edition", "0.38", source]
    for expr, diagnostic in (
        ('ledger.add(1.0, "0.01")', "expected Text"),
        ('ledger.add("NaN", "1.00")', "NumberFormatException"),
        ('ledger.absent()', "Null is not a Bee BigDecimal value"),
        ('ledger.amounts([1.00], "0.01")', "expected List[Text]"),
        ('ledger.amounts(["1", "Infinity"], "0.01")', "Invalid Java BigDecimal at index 1"),
        ('ledger.copy(["0.00"], 2)', "Null is not a Bee Text element at index 1"),
    ):
        source.write_text(imported + f"print {expr}\n", encoding="utf-8")
        rejected = subprocess.run(command, cwd=project, env=ENV, capture_output=True, text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected
    wrong = project / "wrong.toml"
    wrong.write_text(manifest.read_text(encoding="utf-8").replace('returns = "BigDecimal[]"', 'returns = "String[]"', 1),
                     encoding="utf-8")
    rejected = subprocess.run([*CLI, "bind-jvm", wrong, "--verify", "-o", "wrong_decimal"],
                              cwd=project, env=ENV, capture_output=True, text=True, timeout=30)
    assert rejected.returncode and not rejected.stdout and "amounts" in rejected.stderr, rejected
    assert not (project / "wrong_decimal").exists()
    source.write_text(imported + '''print ledger.add("9007199254740993.00000000000001", "0.00000000000002")
print ledger.maybe("1.2300E+7") ?? "missing"
print ledger.maybe("0.00") ?? "missing"
print ledger.maybe(none) ?? "missing"
let amounts: List[Text] = ledger.amounts(["9007199254740993.00000000000001", "-1.0", "0.0000"], "0.00000000000002")
print amounts[0]
print amounts[1]
print amounts[2]
let exponents: List[Text] = ledger.maybe_amounts(["1.2300E+7", "0.00"]) ?? ["missing"]
print exponents[0]
print exponents[1]
let empty: List[Text] = []
print tally(ledger.maybe_amounts(none) ?? ["missing"])
print tally(ledger.maybe_amounts(empty) ?? ["missing"])
''', encoding="utf-8")
    expected = ("9007199254740993.00000000000003\n1.2300E+7\n0.00\nmissing\n"
                "9007199254740993.00000000000003\n-0.99999999999998\n2E-14\n1.2300E+7\n0.00\n1\n0\n")
    live = subprocess.run(command, cwd=project, env=ENV, capture_output=True, text=True, timeout=30)
    assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
    if sys.platform != "linux" or not shutil.which("go") or not os.environ.get("JAVA_HOME"):
        return
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "decimal.hive"
    runtime = project / "runtime"
    shutil.copytree(Path(os.environ["JAVA_HOME"]).resolve(), runtime,
                    ignore=shutil.ignore_patterns("src.zip"), ignore_dangling_symlinks=True)
    subprocess.run([*CLI, "build", source, "--strict", "--edition", "0.38", "--target", "hive",
                    "--jvm-runtime", runtime, "-o", hive],
                   cwd=project, env=ENV, check=True, timeout=180)
    shutil.rmtree(project)
    restored = subprocess.run([native.engine(), "run", hive],
                              cwd=tmp_path, env={"PATH": "", "HOME": str(tmp_path),
                                                 "BPACK_CACHE": str(tmp_path / "cache")},
                              capture_output=True, text=True, timeout=60)
    assert (restored.returncode, restored.stdout, restored.stderr) == (0, expected, ""), restored


def test_scoped_context_loader_restores_on_success_and_failure():
    from b_lang.jvm_runtime import _invoke

    class Thread:
        context = "ambient"

        def getContextClassLoader(self):
            return self.context

        def setContextClassLoader(self, loader):
            self.context = loader

    thread = Thread()

    class JVM:
        def JClass(self, name):
            assert name == "java.lang.Thread"
            return type("JavaThread", (), {"currentThread": lambda: thread})

    class Method:
        def getDeclaringClass(self):
            return self

        def getClassLoader(self):
            return "provider"

        def invoke(self, receiver, should_raise):
            assert receiver is None
            if should_raise:
                assert thread.context == "provider"
                raise RuntimeError("library error")
            return thread.context

    method = Method()
    assert _invoke(JVM(), method, (False,), False) == "ambient"
    assert _invoke(JVM(), method, (False,), True) == "provider"
    assert thread.context == "ambient"
    with pytest.raises(RuntimeError, match="library error"):
        _invoke(JVM(), method, (True,), True)
    assert thread.context == "ambient"


def test_jvm_context_loader_is_explicit_and_boolean(tmp_path):
    for jar in ("first.jar", "second.jar"):
        with ZipFile(tmp_path / jar, "w"):
            pass
    manifest = tmp_path / "provider.toml"
    provider = tmp_path / "sample_lib"
    manifest.write_text(MANIFEST + 'context_loader = "yes"\n')
    with pytest.raises(BError, match="context_loader must be a Boolean"):
        jvm.generate(manifest, provider)
    assert not provider.exists()
    manifest.write_text(MANIFEST + 'context_loader = true\n')
    jvm.generate(manifest, provider)
    lines = (provider / "__init__.py").read_text().splitlines()
    calls = [line for line in lines if line.lstrip().startswith("return _call")]
    assert len(calls) == 2
    assert "'empty'" in calls[0] and "context_loader=True" in calls[0]
    assert "'twice'" in calls[1] and "context_loader" not in calls[1]


def test_jvm_char_units_remain_numeric_across_exact_java_overloads(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "Units.java"
    src.write_text(
        "package sample; public class Units {"
        "public static char echo(char x) {return x;}"
        "public static int echo(int x) {return x + 1;}"
        "public static Character nullable(Character x) {return x;}"
        "public static char[] copy(char[] x) {return x == null ? null : x.clone();}}",
        encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Units.class"
    with ZipFile(tmp_path / "units.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "units.toml"
    declarations = (
        ("unit", "echo", "char"), ("increment", "echo", "int"),
        ("maybe_unit", "nullable", "Character?"), ("units", "copy", "char[]"),
        ("maybe_units", "copy", "char[]?"),
    )
    manifest.write_text('jars = ["units.jar"]\n' + "".join(
        f'[functions.{alias}]\nclass = "sample.Units"\nmethod = "{method}"\n'
        f'args = ["{kind}"]\nreturns = "{kind}"\n' for alias, method, kind in declarations
    ), encoding="utf-8")
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "units_lib"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "client.bee"
    imported = 'use py:units_lib as j\n'
    cmd = [*CLI, "run", "--strict", "--edition", "0.39-preview", source]
    source.write_text(imported + """
print j.unit(65535)
print j.increment(65535)
print j.maybe_unit(none) ?? 999
print j.maybe_unit(0) ?? 999
print write_typed_json(j.units([0, 65, 55357, 56349, 65535]))
print write_typed_json(j.maybe_units(none))
let empty: List[Int] = []
print write_typed_json(j.maybe_units(empty))
""", encoding="utf-8")
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == (
        "65535\n65536\n999\n0\n[0, 65, 55357, 56349, 65535]\nnull\n[]\n"
    )
    for expression, error in (
        ("unit(-1)", "does not fit Java char"),
        ("unit(65536)", "does not fit Java char"),
        ("maybe_unit(128029)", "does not fit Java Character"),
        ("units([0, -1])", "index 1 does not fit Java char[] element"),
        ('unit("A")', "E_TYPE"),
    ):
        source.write_text(imported + f"print j.{expression}\n", encoding="utf-8")
        failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert failed.returncode and not failed.stdout and error in failed.stderr, failed


def test_jvm_float_is_distinct_from_double_and_rounds_once(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "Readings.java"
    src.write_text(
        "package sample; public class Readings {"
        "public static float echo(float x) {return x;}"
        "public static double echo(double x) {return x;}"
        "public static Float box(Float x) {return x;}"
        "public static float[] copy(float[] x) {return x == null ? null : x.clone();}"
        "public static float invalid(float x) {return Float.POSITIVE_INFINITY;}"
        "public static float[] badArray(float[] x) {return new float[]{0f, Float.NaN};}}",
        encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Readings.class"
    with ZipFile(tmp_path / "readings.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "readings.toml"
    declarations = (
        ("single", "echo", "float"), ("double_width", "echo", "double"),
        ("maybe_single", "box", "Float?"), ("single_list", "copy", "float[]"),
        ("maybe_list", "copy", "float[]?"), ("invalid", "invalid", "float"),
        ("invalid_array", "badArray", "float[]"),
    )
    manifest.write_text('jars = ["readings.jar"]\n' + "".join(
        f'[functions.{alias}]\nclass = "sample.Readings"\nmethod = "{method}"\n'
        f'args = ["{kind}"]\nreturns = "{kind}"\n' for alias, method, kind in declarations
    ), encoding="utf-8")
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "readings_lib"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "client.bee"
    imported = 'use py:readings_lib as j\n'
    cmd = [*CLI, "run", "--strict", "--edition", "0.39-preview", source]
    source.write_text(imported + """
print j.single(16777217.0)
print j.double_width(16777217.0)
print j.maybe_single(16777219.0) ?? 0.0
print write_typed_json(j.maybe_single(none))
print write_typed_json(j.single_list([-0.0, 16777217.0, as_decimal("1.401298464324817e-45")]))
print write_typed_json(j.maybe_list(none))
let empty: List[Float] = []
print write_typed_json(j.maybe_list(empty))
""", encoding="utf-8")
    assert subprocess.check_output(cmd, cwd=tmp_path, env=ENV, text=True, timeout=30) == (
        "16777216.0\n16777217.0\n16777220.0\nnull\n"
        "[-0.0, 16777216.0, 1.401298464324817e-45]\nnull\n[]\n"
    )
    for expression, error in (
        ('single(as_decimal("1e40"))', "does not fit a finite Java float"),
        ('maybe_single(as_decimal("1e40"))', "does not fit a finite Java float"),
        ('single_list([0.0, as_decimal("1e40")])', "index 1 does not fit a finite Java float"),
        ("invalid(0.0)", "not a finite Float"),
        ("invalid_array([0.0])", "not a finite Float at index 1"),
    ):
        source.write_text(imported + f"print j.{expression}\n", encoding="utf-8")
        failed = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert failed.returncode and not failed.stdout and error in failed.stderr, failed


def test_jvm_boxed_float_arrays_distinguish_empty_missing_and_null_elements(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "BoxedArrays.java"
    src.write_text(
        "package sample; public class BoxedArrays {"
        "public static Float[] roundTrip(Float[] a) {return a;}"
        "public static float[] roundTrip(float[] a) {return a;}"
        "public static Double[] doubleTrip(Double[] a) {return a;}"
        "public static Float[] missing() {return new Float[]{1.0f,null};}"
        "public static Float[] nonfinite() {return new Float[]{1.0f,Float.NaN};}}",
        encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/BoxedArrays.class"
    with ZipFile(tmp_path / "arrays.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "arrays.toml"
    specs = (
        ("maybe", "roundTrip", ["Float?[]?"], "Float?[]?"),
        ("mandatory", "roundTrip", ["Float[]"], "Float[]"),
        ("binary64", "doubleTrip", ["Double?[]"], "Double?[]"),
        ("invalid_null", "missing", [], "Float[]"),
        ("bad_number", "nonfinite", [], "Float?[]"),
    )
    manifest.write_text('jars = ["arrays.jar"]\n' + "".join(
        f'[functions.{alias}]\nclass = "sample.BoxedArrays"\nmethod = {json.dumps(method)}\n'
        f'args = {json.dumps(args)}\nreturns = {json.dumps(result)}\n'
        for alias, method, args, result in specs
    ), encoding="utf-8")
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o"]
    subprocess.run([*bind, "boxed_arrays"], cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "report.bee"
    imported = "use py:boxed_arrays as j\n"
    cmd = [*CLI, "run", "--strict", "--edition", "0.39-preview", source]
    source.write_text(imported + '''let cells: List[Option[Float]] = read_json("[-0.0,null,16777217.0]")
print write_typed_json(j.maybe(cells))
print write_typed_json(j.maybe(none))
let empty: List[Option[Float]] = []
print write_typed_json(j.maybe(empty))
print write_typed_json(j.binary64(cells))
print write_typed_json(j.mandatory([-0.0,2.5]))
''', encoding="utf-8")
    got = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert not got.returncode and not got.stderr, got
    lines = got.stdout.splitlines()
    assert [json.loads(row) for row in lines] == [[-0.0, None, 16777216.0], None, [],
                                                 [-0.0, None, 16777217.0], [-0.0, 2.5]]
    assert lines[0].startswith("[-0.0") and lines[3].startswith("[-0.0")
    for line, diagnostic in (
        ('print j.mandatory(["wrong"])', "E_TYPE"),
        ('print j.invalid_null()', "Null is not a Bee Float element at index 1"),
        ('print j.bad_number()', "not a finite Float at index 1"),
        ('print j.mandatory([as_decimal("1e100")])', "at index 0 does not fit a finite Java float"),
    ):
        source.write_text(imported + line + "\n", encoding="utf-8")
        rejected = subprocess.run(cmd, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected
    manifest.write_text(manifest.read_text().replace('returns = "Float[]"\n', 'returns = "float[]"\n', 1),
                        encoding="utf-8")
    wrong = subprocess.run([*bind, "wrong_array"], cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert wrong.returncode and "no matching public static JVM method" in wrong.stderr and not (tmp_path / "wrong_array").exists()


def test_jvm_uuid_text_preserves_exact_overload_and_optional_values(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "Identifier.java"
    src.write_text(
        "package sample; import java.util.UUID; public class Identifier {"
        "public static UUID same(UUID id) {return id;}"
        "public static String same(String id) {return \"wrong overload\";}"
        "public static UUID missing() {return null;} }", encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], check=True, timeout=30)
    relative = "sample/Identifier.class"
    with ZipFile(tmp_path / "identifier.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "identifier.toml"
    manifest.write_text('''jars = ["identifier.jar"]
[functions.known]
class = "sample.Identifier"
method = "same"
args = ["UUID"]
returns = "UUID"
[functions.maybe]
class = "sample.Identifier"
method = "same"
args = ["UUID?"]
returns = "UUID?"
[functions.missing]
class = "sample.Identifier"
method = "missing"
args = []
returns = "UUID"
''', encoding="utf-8")
    binding = subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "local_uuid"],
                             cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert binding.returncode == 0, binding.stderr
    source = tmp_path / "app.bee"
    imported = "use py:local_uuid as ids\n"
    command = [*CLI, "run", "--strict", "--edition", "0.39-preview", source]
    source.write_text(imported + '''print ids.known("6BA7B810-9DAD-11D1-80B4-00C04FD430C8")
print ids.maybe(none) ?? "missing"
''', encoding="utf-8")
    ran = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert (ran.returncode, ran.stdout, ran.stderr) == (
        0, "6ba7b810-9dad-11d1-80b4-00c04fd430c8\nmissing\n", ""), ran
    for expr, diagnostic in (
        ('ids.known("1-1-1-1-1")', "requires canonical"),
        ('ids.known("6ba7b8109dad11d180b400c04fd430c8")', "requires canonical"),
        ('ids.known(17)', "expected Text"),
        ('ids.missing()', "Null is not a Bee UUID value"),
    ):
        source.write_text(imported + f"print {expr}\n", encoding="utf-8")
        ran = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert ran.returncode and not ran.stdout and diagnostic in ran.stderr, ran


def test_jvm_uuid_arrays_keep_container_and_element_nullability_separate(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "BatchIds.java"
    src.write_text(
        "package sample; import java.util.UUID; public class BatchIds {"
        "public static UUID[] roundTrip(UUID[] ids) {return ids;}"
        "public static String[] roundTrip(String[] ids) {return new String[]{\"wrong overload\"};}"
        "public static UUID[] missing() {return new UUID[]{null};}}",
        encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], check=True, timeout=30)
    relative = "sample/BatchIds.class"
    with ZipFile(tmp_path / "batch.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "batch.toml"
    specs = (
        ("maybe", "roundTrip", ["UUID?[]?"], "UUID?[]?"),
        ("strict", "roundTrip", ["UUID[]"], "UUID[]"),
        ("missing", "missing", [], "UUID[]"),
    )
    manifest.write_text('jars = ["batch.jar"]\n' + "".join(
        f'[functions.{alias}]\nclass = "sample.BatchIds"\nmethod = {json.dumps(method)}\n'
        f'args = {json.dumps(args)}\nreturns = {json.dumps(result)}\n'
        for alias, method, args, result in specs
    ), encoding="utf-8")
    binding = subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "batch_ids"],
                             cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert not binding.returncode, binding
    source = tmp_path / "app.bee"
    imported = "use py:batch_ids as ids\n"
    command = [*CLI, "run", "--strict", "--edition", "0.39-preview", source]
    source.write_text(imported + '''let names: List[Option[Text]] = read_json("[\\"6BA7B810-9DAD-11D1-80B4-00C04FD430C8\\",null]")
let empty: List[Option[Text]] = []
print write_typed_json(ids.maybe(names))
print write_typed_json(ids.maybe(none))
print write_typed_json(ids.maybe(empty))
print write_typed_json(ids.strict(["6BA7B810-9DAD-11D1-80B4-00C04FD430C8"]))
''', encoding="utf-8")
    ok = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert not ok.returncode and not ok.stderr, ok
    expected = "6ba7b810-9dad-11d1-80b4-00c04fd430c8"
    assert [json.loads(line) for line in ok.stdout.splitlines()] == [[expected, None], None, [], [expected]]
    for body, diagnostic in (
        ('print ids.strict(["1-1-1-1-1"])', "canonical UUID text at index 0"),
        ('print ids.strict([17])', "expected List[Text]"),
        ('print ids.missing()', "Null is not a Bee UUID element at index 0"),
    ):
        source.write_text(imported + body + "\n", encoding="utf-8")
        rejected = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected


def test_jvm_duration_uses_iso_text_and_keeps_nullable_reference(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "Timeouts.java"
    src.write_text(
        "package sample; import java.time.Duration; public class Timeouts {"
        "public static Duration nanos(Duration value, long n) {return value.plusNanos(n);}"
        "public static Duration same(Duration value) {return value;} }", encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    relative = "sample/Timeouts.class"
    with ZipFile(tmp_path / "timeouts.jar", "w") as archive:
        archive.write(tmp_path / relative, relative)
    manifest = tmp_path / "timeouts.toml"
    manifest.write_text('''jars = ["timeouts.jar"]
[functions.nanos]
class = "sample.Timeouts"
method = "nanos"
args = ["Duration", "long"]
returns = "Duration"
[functions.maybe]
class = "sample.Timeouts"
method = "same"
args = ["Duration?"]
returns = "Duration?"
''', encoding="utf-8")
    bind = [*CLI, "bind-jvm", manifest, "--verify", "-o", "timeouts"]
    subprocess.run(bind, cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "client.bee"
    command = [*CLI, "run", source, "--strict", "--edition", "0.38"]
    prefix = "use py:timeouts as t\n"
    for expr, diagnostic in (
        ('t.nanos(1, 0)', b"expected Text"),
        ('t.nanos("P1M", 0)', b"Invalid ISO-8601 Java Duration"),
    ):
        source.write_text(prefix + f"print {expr}\n", encoding="utf-8")
        bad = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, timeout=30)
        assert bad.returncode and not bad.stdout and diagnostic in bad.stderr, bad
    source.write_text(prefix + '''print t.nanos("P2DT0.000000123S", -124)
print t.maybe("PT0S") ?? "missing"
print t.maybe(none) ?? "missing"
''', encoding="utf-8")
    observed = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, timeout=30)
    expected = b"PT47H59M59.999999999S\nPT0S\nmissing\n"
    assert (observed.returncode, observed.stdout, observed.stderr) == (0, expected, b""), observed


def test_jvm_primitive_optionals_keep_absence_zero_width_and_null_distinct(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "Stats.java"
    src.write_text('''package sample;
import java.util.OptionalInt;
import java.util.OptionalLong;
import java.util.stream.IntStream;
import java.util.stream.LongStream;
public class Stats {
  public static OptionalInt minimum(int[] rows) { return IntStream.of(rows).min(); }
  public static OptionalLong maximum(long[] rows) { return LongStream.of(rows).max(); }
  public static OptionalInt integer(OptionalInt value) { return value; }
  public static OptionalLong wide(OptionalLong value) { return value; }
  public static OptionalInt javaNull() { return null; }
}
''', encoding="utf-8")
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    jarfile = tmp_path / "stats.jar"
    with ZipFile(jarfile, "w") as archive:
        archive.write(tmp_path / "sample/Stats.class", "sample/Stats.class")
    manifest = tmp_path / "stats.toml"
    declarations = [("minimum", "int[]", "OptionalInt"), ("maximum", "long[]", "OptionalLong"),
                    ("integer", "OptionalInt", "OptionalInt"), ("wide", "OptionalLong", "OptionalLong"),
                    ("javaNull", None, "OptionalInt")]
    manifest.write_text('jars = ["stats.jar"]\n' + ''.join(
        f'\n[functions.{method}]\nclass = "sample.Stats"\nmethod = "{method}"\n'
        f'args = {json.dumps([arg] if arg else [])}\nreturns = "{result}"\n'
        for method, arg, result in declarations
    ), encoding="utf-8")
    subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "int_stats"],
                   cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "report.bee"
    prefix = "use py:int_stats as j\n"
    source.write_text(prefix + '''let no_rows: List[Int] = []
print j.minimum(no_rows) ?? 17
print j.minimum([0, 2]) ?? 17
print j.minimum([-2147483648, 2]) ?? 17
print j.maximum([9223372036854775807, 2]) ?? 17
print j.wide(-9223372036854775808) ?? 17
print j.integer(none) ?? 17
print j.wide(j.minimum([0, 2])) ?? 17
''', encoding="utf-8")
    run = [*CLI, "run", source, "--strict", "--edition", "0.39-preview"]
    got = subprocess.run(run, cwd=tmp_path, env=ENV, capture_output=True, timeout=30)
    expected = b"17\n0\n-2147483648\n9223372036854775807\n-9223372036854775808\n17\n0\n"
    assert (got.returncode, got.stdout, got.stderr) == (0, expected, b""), got
    for expr, diagnostic in (
        ('j.integer("0")', b"expected Option[Int]"),
        ("j.integer(2147483648)", b"does not fit Java OptionalInt"),
        ("j.wide(9223372036854775808)", b"does not fit Java OptionalLong"),
        ("j.javaNull()", b"Null is not a Bee OptionalInt value"),
    ):
        source.write_text(prefix + f"print {expr} ?? 17\n", encoding="utf-8")
        bad = subprocess.run(run, cwd=tmp_path, env=ENV, capture_output=True, timeout=30)
        assert bad.returncode and not bad.stdout and diagnostic in bad.stderr, bad


def test_jvm_optional_double_keeps_absence_signed_zero_and_finite_values(tmp_path):
    pytest.importorskip("jpype")
    src = tmp_path / "OptionalStats.java"
    src.write_text("""package sample;
import java.util.OptionalDouble;
import java.util.stream.DoubleStream;
public class OptionalStats {
  public static OptionalDouble mean(double[] rows) { return DoubleStream.of(rows).average(); }
  public static OptionalDouble echo(OptionalDouble value) { return value; }
  public static long bits(OptionalDouble value) {
    return value.isPresent() ? Double.doubleToRawLongBits(value.getAsDouble()) : 7L;
  }
  public static OptionalDouble invalid() { return OptionalDouble.of(Double.NaN); }
  public static OptionalDouble infinite() { return OptionalDouble.of(Double.POSITIVE_INFINITY); }
  public static OptionalDouble javaNull() { return null; }
}
""", encoding="utf-8")
    subprocess.run([*_javac(), "-d", tmp_path, src], cwd=tmp_path, check=True, timeout=30)
    with ZipFile(tmp_path / "stats.jar", "w") as archive:
        archive.write(tmp_path / "sample/OptionalStats.class", "sample/OptionalStats.class")
    manifest = tmp_path / "stats.toml"
    methods = [
        ("mean", ["double[]"], "OptionalDouble"),
        ("echo", ["OptionalDouble"], "OptionalDouble"),
        ("bits", ["OptionalDouble"], "long"),
        *[(name, [], "OptionalDouble") for name in ("invalid", "infinite", "javaNull")],
    ]
    manifest.write_text('jars = ["stats.jar"]\n' + "".join(
        f'\n[functions.{name}]\nclass = "sample.OptionalStats"\nmethod = "{name}"\n'
        f'args = {json.dumps(args)}\nreturns = "{result}"\n'
        for name, args, result in methods
    ), encoding="utf-8")
    subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "float_stats"],
                   cwd=tmp_path, env=ENV, check=True, timeout=30)
    source = tmp_path / "report.bee"
    prefix = "use py:float_stats as j\n"
    source.write_text(prefix + """let no_rows: List[Float] = []
let absent: Option[Float] = j.mean(no_rows)
let present: Option[Float] = j.mean([0.5, 1.0])
print write_typed_json(absent)
print write_typed_json(present)
print write_typed_json(j.echo(0.0))
print write_typed_json(j.echo(-0.0))
print j.bits(j.echo(-0.0))
print j.bits(j.echo(none))
""", encoding="utf-8")
    run = [*CLI, "run", source, "--strict", "--edition", "0.39-preview"]
    got = subprocess.run(run, cwd=tmp_path, env=ENV, capture_output=True, timeout=30)
    assert (got.returncode, got.stdout, got.stderr) == (
        0, b"null\n0.75\n0.0\n-0.0\n-9223372036854775808\n7\n", b""
    ), got
    for expr, diagnostic in (
        ('j.echo("0.0")', b"expected Option[Float]"),
        ("j.invalid()", b"Java OptionalDouble result is not a finite Float"),
        ("j.infinite()", b"Java OptionalDouble result is not a finite Float"),
        ("j.javaNull()", b"Null is not a Bee OptionalDouble value"),
    ):
        source.write_text(prefix + f"print {expr}\n", encoding="utf-8")
        bad = subprocess.run(run, cwd=tmp_path, env=ENV, capture_output=True, timeout=30)
        assert bad.returncode and not bad.stdout and diagnostic in bad.stderr, bad


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), True])
def test_jvm_optional_double_rejects_bad_input_before_loading_java(invalid):
    from b_lang import jvm_runtime

    # No provider JAR or JVM is needed to reject an invalid optional argument.
    with pytest.raises(ValueError, match="OptionalDouble argument requires a finite Bee Float"):
        jvm_runtime.call(None, "unused", (), "sample.OptionalStats", "echo",
                         ("OptionalDouble",), "OptionalDouble", (invalid,))


def test_jvm_char_sequences_copy_text_and_keep_nullability_separate(tmp_path):
    pytest.importorskip("jpype")
    source = tmp_path / "Labels.java"
    source.write_text(
        """package sample;
public class Labels {
  public static CharSequence[] mirror(CharSequence[] in) {
    if (in == null) return null;
    CharSequence[] out = new CharSequence[in.length];
    for (int i = 0; i < in.length; i++)
      if (in[i] != null) out[i] = new StringBuilder(in[i]);
    return out;
  }
  public static String[] mirror(String[] in) { return new String[]{"wrong overload"}; }
  public static CharSequence echo(CharSequence in) {
    return in == null ? null : new StringBuilder(in);
  }
  public static CharSequence[] missing() { return new CharSequence[]{null}; }
}
""", encoding="utf-8",
    )
    subprocess.run([*_javac(), "-d", tmp_path, source], cwd=tmp_path, check=True, timeout=30)
    with ZipFile(tmp_path / "labels.jar", "w") as archive:
        archive.write(tmp_path / "sample/Labels.class", "sample/Labels.class")
    specs = [
        ("convert", "mirror", ["CharSequence?[]?"], "CharSequence?[]?"),
        ("echo", "echo", ["CharSequence?"], "CharSequence?"),
        ("strict", "missing", [], "CharSequence[]"),
    ]
    manifest = tmp_path / "labels.toml"
    header = 'jars = ["labels.jar"]\n'
    manifest.write_text(header + "".join(
        f'[functions.{alias}]\nclass = "sample.Labels"\nmethod = {json.dumps(method)}\n'
        f'args = {json.dumps(args)}\nreturns = {json.dumps(result)}\n'
        for alias, method, args, result in specs
    ), encoding="utf-8")
    result = subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "labels"], cwd=tmp_path,
                            env=ENV, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result
    bad_manifest = tmp_path / "bad.toml"
    bad_manifest.write_text(manifest.read_text(encoding="utf-8").replace('["CharSequence?[]?"]', '["String[]"]', 1),
                            encoding="utf-8")
    result = subprocess.run([*CLI, "bind-jvm", bad_manifest, "--verify", "-o", "incorrect"], cwd=tmp_path,
                            env=ENV, capture_output=True, text=True, timeout=30)
    assert result.returncode and "Expected exact public static JVM signature" in result.stderr, result
    program = tmp_path / "client.bee"
    prefix = "use py:labels as j\n"
    command = [*CLI, "run", program, "--strict", "--edition", "0.39-preview"]
    program.write_text(prefix + '''let labels: List[Option[Text]] = ["", none, "Å🚀"]
let empty: List[Option[Text]] = []
print write_typed_json(j.convert(labels))
print write_typed_json(j.convert(none))
print write_typed_json(j.convert(empty))
print write_typed_json(j.echo("Namn 🚀"))
print write_typed_json(j.echo(none))
''', encoding="utf-8")
    result = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and not result.stderr, result
    assert list(map(json.loads, result.stdout.splitlines())) == [["", None, "Å🚀"], None, [], "Namn 🚀", None]
    for body, message in [
        ("print j.strict()", "Null is not a Bee Text element at index 0"),
        ("print j.echo(12)", "expected Option[Text]"),
    ]:
        program.write_text(prefix + body + "\n", encoding="utf-8")
        result = subprocess.run(command, cwd=tmp_path, env=ENV, capture_output=True, text=True, timeout=30)
        assert result.returncode and not result.stdout and message in result.stderr, result
