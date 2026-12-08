"""Preserve timestamp instants and null at the ordinary JVM boundary."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from b_lang import native
from test_jvm import CLI, ENV, _javac


def test_jvm_instant_preserves_nanos_pre_epoch_and_nullable(tmp_path):
    pytest.importorskip("jpype")
    java = shutil.which("java")
    if not java:
        pytest.skip("direct comparison needs a JVM")
    project = tmp_path / "source"
    project.mkdir()
    src = project / "Times.java"
    src.write_text("""
package sample;
import java.time.Instant;
public class Times {
  public static Instant add(Instant value, long nanos) { return value.plusNanos(nanos); }
  public static Instant identity(Instant value) { return value; }
  public static long seconds(Instant value) { return value.getEpochSecond(); }
  public static Instant none() { return null; }
  public static void main(String[] args) {
    var before = Instant.parse("1970-01-01T01:00:00.000000001+01:00");
    var previous = add(before, -2L);
    System.out.println(previous);
    System.out.println(seconds(previous));
    System.out.println(identity(Instant.parse("2026-12-08T11:00:00.123456789Z")));
    System.out.println(identity(Instant.EPOCH));
    System.out.println(identity(null) == null ? "missing" : "not missing");
  }
}
""", encoding="utf-8")
    subprocess.run([*_javac(), "-d", project, src], cwd=project, check=True, timeout=30)
    relative = "sample/Times.class"
    jar = project / "times.jar"
    with ZipFile(jar, "w") as archive:
        archive.write(project / relative, relative)
    expected = subprocess.check_output([java, "-cp", jar, "sample.Times"], cwd=project, timeout=30)
    assert expected.splitlines() == [b"1969-12-31T23:59:59.999999999Z", b"-1",
                                     b"2026-12-08T11:00:00.123456789Z",
                                     b"1970-01-01T00:00:00Z", b"missing"]
    manifest = project / "times.toml"
    manifest.write_text('''jars = ["times.jar"]
[functions.add]
class = "sample.Times"
method = "add"
args = ["Instant", "long"]
returns = "Instant"
[functions.maybe]
class = "sample.Times"
method = "identity"
args = ["Instant?"]
returns = "Instant?"
[functions.seconds]
class = "sample.Times"
method = "seconds"
args = ["Instant"]
returns = "long"
[functions.bad_null]
class = "sample.Times"
method = "none"
args = []
returns = "Instant"
''', encoding="utf-8")
    env = {**ENV, "B_CACHE_DIR": str(tmp_path / "build-cache"), "BPACK_CACHE": str(tmp_path / "sender-cache")}
    subprocess.run([*CLI, "bind-jvm", manifest, "--verify", "-o", "times"],
                   cwd=project, env=env, check=True, timeout=30)

    source = project / "report.bee"
    imported = "use py:times as t\n"
    command = [*CLI, "run", source, "--strict", "--edition", "0.39-preview"]
    for expression, message in (
        ("t.add(0, 0)", b"expected Text"),
        ('t.add("2026-12-08T11:00:00", 0)', b"Invalid ISO-8601 Java Instant"),
        ('t.add("2026-02-31T00:00:00Z", 0)', b"Invalid ISO-8601 Java Instant"),
        ("t.bad_null()", b"Null is not"),
    ):
        source.write_text(imported + "print " + expression + "\n", encoding="utf-8")
        rejected = subprocess.run(command, cwd=project, env=env, capture_output=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and message in rejected.stderr, rejected

    source.write_text(imported + '''let before = t.add("1970-01-01T01:00:00.000000001+01:00", -2)
print before
print t.seconds(before)
print t.maybe("2026-12-08T11:00:00.123456789Z") ?? "missing"
print t.maybe("1970-01-01T00:00:00Z") ?? "missing"
print t.maybe(none) ?? "missing"
''', encoding="utf-8")
    observed = subprocess.run(command, cwd=project, env=env, capture_output=True, timeout=30)
    assert (observed.returncode, observed.stdout, observed.stderr) == (0, expected, b""), observed

    runtime = os.environ.get("JAVA_HOME")
    if sys.platform != "linux" or not runtime or not shutil.which("go"):
        return
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "timestamps.hive"
    subprocess.run([*CLI, "build", source, "--strict", "--edition", "0.39-preview",
                    "--target", "hive", "--jvm-runtime", runtime, "-o", hive],
                   cwd=project, env=env, check=True, timeout=180)
    shutil.rmtree(project)
    isolated = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "receive"),
                "JAVA_HOME": str(tmp_path / "no-system-jvm")}
    replay = subprocess.run([native.engine(), "run", hive], cwd=tmp_path, env=isolated,
                            capture_output=True, timeout=60)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, b""), replay
