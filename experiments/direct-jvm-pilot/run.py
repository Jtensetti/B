"""Reproduce the two-JAR Linux JNI pilot, not a supported provider builder."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from b_lang.bpack import _archive

ASSETS = Path(__file__).resolve().parent
RECEIPTS = {
    "commons-lang3-3.1.jar": "131f0519a8e4602e47cf024bfd7e0834bcf5592a7207f9a2fdb711d4f5afc166",
    "commons-lang3-3.2.jar": "925cf36bc919d21ebc91a9bc3899327082fb14d5aa7584a3835995f60b44c72c",
}
CALLS = ["0", "7", "1", "7", "0", "4", "1", "4", "0", "7", "1", "7", "0", "0", "1", "0"]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(argv, *, cwd, env=None, timeout=60):
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, check=True, timeout=timeout).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bvm", "jdk", "include", "jars", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if platform.system() != "Linux":
        parser.error("this experiment is Linux only")
    bvm, jdk, include, jars, output = (getattr(args, name).resolve() for name in ("bvm", "jdk", "include", "jars", "out"))
    if output.exists():
        parser.error("the requested output directory already exists")
    for jar, digest in RECEIPTS.items():
        if sha(jars / jar) != digest:
            parser.error(f"unexpected SHA-256 for {jar}")
    output.mkdir()
    with TemporaryDirectory(prefix="bee-jni-pilot-", dir=output) as temp:
        work = Path(temp)
        for name in ("BeeJni.java", "bridge.c", "probe.bee", "LICENSE", "jvm.json"):
            shutil.copyfile(ASSETS / name, work / name)
        glue = work / "glue"
        glue.mkdir()
        run([jdk / "bin/javac", "-d", glue, work / "BeeJni.java"], cwd=work)
        expected = run([jdk / "bin/java", "-cp", glue, "BeeJni",
                        *(jars / name for name in RECEIPTS), *CALLS], cwd=work)
        if expected != b"0\n1\n1\n1\n0\n1\n0\n0\n":
            raise ValueError(f"unexpected direct Java results: {expected!r}")
        run(["cc", "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-pthread",
             "-I", include, "-I", include / "linux", work / "bridge.c", "-ldl", "-o", work / "bridge.so"],
            cwd=work)
        native = work / "native.hive"
        run([bvm, "build-native-hive", "probe.bee", "--provider", "j=jvm.json",
             "--edition", "0.39-preview", "-o", native], cwd=work)
        stage = work / "stage"
        stage.mkdir()
        with ZipFile(native) as archive:
            manifest = json.loads(archive.read("bpack.json"))
            target = manifest["targets"][0]
            for member in target["files"]:
                final = stage / member["path"]
                final.parent.mkdir(parents=True, exist_ok=True)
                payload = archive.read("blobs/" + member["sha256"])
                if hashlib.sha256(payload).hexdigest() != member["sha256"]:
                    raise ValueError("unexpected native Hive member")
                final.write_bytes(payload)
                final.chmod(0o755 if member["executable"] else 0o644)
        shutil.copytree(jdk, stage / "jvm", ignore=shutil.ignore_patterns("src.zip"), ignore_dangling_symlinks=True)
        shutil.copytree(glue, stage / "glue")
        deps = stage / "jars"
        deps.mkdir()
        for jar in RECEIPTS:
            shutil.copy2(jars / jar, deps / jar)
        target = {key: value for key, value in target.items() if key != "files"}
        hive = output / "java-in-bee.hive"
        _archive(stage, hive, manifest["edition"], target, manifest["external_requirements"], "fast-start")
    samples = (
        ("ordinary", "archive.hive", None),
        ("bee-Å🐝", "archive.hive", None),
        ("ordinary", "arkiv-Å🐝.hive", "C"),
        ("bee-Å🐝", "archive.hive", "C.UTF-8"),
    )
    receipt = sha(hive)
    for cache_name, archive_name, locale in samples:
        with TemporaryDirectory(prefix="bee-jni-receiver-", dir=output) as temp:
            private = Path(temp)
            delivery = private / archive_name
            shutil.copyfile(hive, delivery)
            env = {"PATH": "/no-installed-tools", "HOME": str(private), "TMPDIR": str(private),
                   "BPACK_CACHE": str(private / cache_name)}
            if locale is not None:
                env["LC_ALL"] = locale
            observed = run([bvm, "run", "--expect-sha256", receipt, delivery], cwd=private, env=env)
            if observed != expected:
                raise ValueError(f"Bee and direct Java differ: {observed!r} vs {expected!r}")
    print(json.dumps({"archive_bytes": hive.stat().st_size, "sha256": receipt,
                      "observed": expected.decode().splitlines(), "replay_cases": len(samples)}))


if __name__ == "__main__":
    main()
