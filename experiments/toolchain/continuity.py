"""Check sealed compiler and application continuity without an installed development environment."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zlib


EXE = ".exe" if os.name == "nt" else ""
EDITION = ("--edition", "0.39-preview")
BOM = b"\xef\xbb\xbf"
INPUT = b"21\n"
RESULT = b"42\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def execute(root, *command, data=b""):
    # A missing host must be observable. Keep only the Windows loader settings.
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        env.update(PATH="", HOME=temp, USERPROFILE=temp, TMPDIR=temp, TEMP=temp, TMP=temp,
                   BPACK_CACHE=str(Path(temp) / "cache"))
        return subprocess.run(command, cwd=root, env=env, input=data, capture_output=True, timeout=60)


def run(root, *command, data=b"", output=b"", error=None):
    result = execute(root, *command, data=data)
    if error is None:
        good = result.returncode == 0 and not result.stderr and (output is None or result.stdout == output)
    else:
        good = result.returncode == 1 and not result.stdout and error in result.stderr
    require(good, f"{command} returned {result.returncode} with {result.stdout[:200]!r} / {result.stderr[:200]!r}")
    return result.stdout


def image(prefix, data, tag):
    return prefix + data + len(data).to_bytes(8, "little") + sha256(data).digest() + tag


def packaging(work, engine, bee, runner):
    installed = bee.read_bytes()
    prefix = runner.read_bytes()
    payload = installed[len(prefix):-48]
    require(payload.startswith(b"B2") and installed == image(prefix, payload, b"BEETOOL1"),
            "expected one compact compiler Hive appended to the exact runner")
    require(zlib.crc32(payload[6:]) == int.from_bytes(payload[2:6], "little"), "bad compiler Hive checksum")
    compiler = work / "compiler.hive"
    compiler.write_bytes(payload)
    product = work / ("compiler tool" + EXE)
    args = (engine, "toolchain", "--expect-sha256", sha(compiler), compiler, product, "--runner-sha256")
    for wrong in engine, bee:
        run(work, *args, sha(wrong), wrong, error=b"E_TOOLCHAIN")
        require(not product.exists(), "accepted an engine or already installed compiler as an empty runner")

    def publish(_):
        return execute(work, *args, sha(runner), runner)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, range(2)))
    require(sorted(r.returncode for r in results) == [0, 1] and not any(r.stdout for r in results),
            "concurrent installations must have one winner")
    require(product.read_bytes() == installed, "concurrent install changed the compiler image")
    run(work, engine, "verify", "--standalone", "--expect-sha256", sha(product), product, output=None)
    # Check the Hive's internal checksum independently of the outer footer.
    damaged = work / ("damaged" + EXE)
    altered = payload[:2] + bytes([payload[2] ^ 1]) + payload[3:]
    damaged.write_bytes(image(prefix, altered, b"BEETOOL1"))
    run(work, engine, "verify", "--standalone", "--expect-sha256", sha(damaged), damaged, error=b"checksum")

    # A normal seed has the same Go module and machine as the toolchain.
    # It does not interpret BEETOOL1, even when the appended data is valid.
    wrong_prefix = work / ("ordinary seed" + EXE)
    wrong_prefix.write_bytes(image(engine.read_bytes(), payload, b"BEETOOL1"))
    run(work, engine, "verify", "--standalone", "--expect-sha256", sha(wrong_prefix), wrong_prefix, error=b"E_")
    failed = work / "wrong-prefix.hive"
    run(work, engine, "recover", wrong_prefix, "-o", failed, "--executable-snapshot",
        "--expect-sha256", sha(wrong_prefix), "--new", error=b"E_")
    require(not failed.exists(), "accepted the wrong executable as an installed compiler")

    # Retain the early raw Comb format while ensuring its longer body is
    # removed in full when creating an application.
    old = work / ("uncompressed" + EXE)
    old.write_bytes(image(prefix, zlib.decompress(payload[6:], wbits=-15), b"BEETOOL1"))
    old.chmod(0o755)
    version = run(work, product, "--version", output=None)
    run(work, old, "--version", output=version)
    return product, old, version


def check_inputs(root, bee, app, module, project):
    lock = root / (app.name + ".api-lock.json")
    lock.write_bytes(b'{"keep":"original contract"}\n')
    # The default native output is reserved too, even when the name is
    # another hard link to input metadata. Replacing the link is a clobber.
    implicit = root / (app.stem + EXE)
    os.link(lock, implicit)
    try:
        run(root, bee, "build", app, error=b"E_OUTPUT")
        require(implicit.samefile(lock), "overwrote the implicit native output alias")
        for target in ("native", "comb"):
            run(root, bee, "build", app, "--target", target, "-o", lock, error=b"E_OUTPUT")
        require(lock.read_bytes() == b'{"keep":"original contract"}\n', "changed the adjacent API lock")
    finally:
        implicit.unlink()
        lock.unlink()

    for protected in (app, module, project, bee):
        original = sha(protected)
        alias = root / ("output alias" + EXE)
        os.link(protected, alias)
        for target in ("comb", "hive", "native"):
            run(root, bee, "build", app, "--target", target, "-o", alias, error=b"E_OUTPUT")
            require(sha(protected) == original and alias.samefile(protected), f"replaced {protected.name} or alias")
        alias.unlink()


def verify(work, engine, bee, runner):
    tool, old, version = packaging(work, engine, bee, runner)
    root = work / "rates and fees"
    root.mkdir()
    project = root / "b.toml"
    project.write_bytes(b'[language]\nedition="0.39-preview"\n')
    app = root / "app.bee"
    module = root / "fee.bee"
    app.write_bytes(BOM + b'import "./fee" as rate\r\nlet n: Int = read_json(next_line())\r\nprint rate.twice(n)\r\n')
    module.write_bytes(BOM + b"fn twice(n: Int) -> Int = n * 2\r\n")
    check_inputs(root, tool, app, module, project)

    reference = work / "reference.comb"
    comb = work / "app.comb"
    for compiler, file in ((engine, reference), (tool, comb)):
        run(root, compiler, "build", app, *EDITION, "--target", "comb", "-o", file)
    require(comb.read_bytes() == reference.read_bytes(), "BOM/CRLF application or module differs from seed")
    hive = work / "app.hive"
    run(root, tool, "build", app, "--target", "hive", "--requires", "offline rates", "-o", hive)
    run(root, tool, "verify", "--no-declared-externals", hive, error=b"external requirements")
    run(root, tool, "verify", "--allow-requirement", "offline rates", hive, output=None)

    snapshot = work / "tool.hive"
    run(root, engine, "recover", tool, "-o", snapshot, "--executable-snapshot", "--expect-sha256", sha(tool), "--new")
    run(root, engine, "verify", "--embedded-native", "--expect-sha256", sha(snapshot), snapshot, output=None)
    pinned = (engine, "run", "--expect-sha256", sha(snapshot), snapshot)
    run(root, *pinned, "--version", output=version)
    expected = image(runner.read_bytes(), comb.read_bytes(), b"BIRAPP01")
    binaries = []
    for name, command in (("current", (tool,)), ("legacy", (old,)), ("snapshot", pinned)):
        output = work / (name + EXE)
        run(root, *command, "build", app, "--target", "native", "-o", output)
        require(output.read_bytes() == expected, f"{name} built a different application or nested a compiler")
        binaries.append(output)

    shutil.rmtree(root)
    # No source or project is left. Installed products must ignore an
    # unrelated local project even if parsing that project would fail.
    (work / "b.toml").write_bytes(b"not valid TOML []")
    for compiler in engine, tool:
        run(work, compiler, "check", comb)
        run(work, compiler, "run", comb, data=INPUT, output=RESULT)
        run(work, compiler, "run", hive, data=INPUT, output=RESULT)
        run(work, compiler, "run", "--expect-sha256", sha(hive), hive, data=INPUT, output=RESULT)
        run(work, compiler, "run", "--expect-sha256", "0" * 64, hive, data=INPUT, error=b"SHA-256 mismatch")
    checked = run(work, tool, "check", "--json", comb, output=None)
    require(json.loads(checked) == {"ok": True}, "wrong machine diagnostic for isolated Comb")
    # Do not let a change in extension case turn precompiled code into
    # source, especially on case-insensitive recipient filesystems.
    for name in ("renamed.COMB", "renamed.BIR"):
        upper = work / name
        shutil.copyfile(comb, upper)
        run(work, tool, "run", upper, data=INPUT, output=RESULT)
        run(work, tool, "check", upper)
        checked = run(work, tool, "check", "--json", upper, output=None)
        require(json.loads(checked) == {"ok": True}, f"did not recognize {name} as precompiled code")

    damaged = work / "broken.comb"
    damaged.write_bytes(b'{"unreadable":')
    result = execute(work, tool, "check", "--json", damaged)
    require(result.returncode == 1 and not result.stderr and json.loads(result.stdout).get("error") == "E_BIR",
            "expected one structured Comb error independent of the surrounding source project")
    for binary in binaries:
        run(work, binary, data=INPUT, output=RESULT)
    print("Verified concurrent installation, protected inputs, compact and raw compiler images, "
          "BOM/CRLF modules, snapshot builds and project-independent delivery.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "bee", "runner"):
        parser.add_argument("--" + name, type=Path, required=True)
    inputs = {k: path.resolve(strict=True) for k, path in vars(parser.parse_args()).items()}
    with tempfile.TemporaryDirectory(prefix="bee-continuity-") as work:
        verify(Path(work), **inputs)


if __name__ == "__main__":
    main()
