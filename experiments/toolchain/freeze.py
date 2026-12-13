"""Reproduce a frozen Bee project after removing its original files and compiler."""
import argparse
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import tomllib
from zipfile import ZipFile


TOOL = "bin/bee" + (".exe" if os.name == "nt" else "")
EDITION = "0.39-preview"
SECRET = b"unrelated-private-sentinel-9407"
WRONG = "0" * 64


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(root, *command, data=b"", expect=None, reject=False):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        env.update(PATH="", HOME=temp, USERPROFILE=temp, TMPDIR=temp, TEMP=temp, TMP=temp,
                   BPACK_CACHE=str(Path(temp) / "cache"))
        result = subprocess.run(command, cwd=root, env=env, input=data, capture_output=True, timeout=60)
    if reject:
        ok = result.returncode == 1 and not result.stdout and result.stderr
    else:
        ok = result.returncode == 0 and not result.stderr and (expect is None or result.stdout == expect)
    require(ok, f"{command} returned {result.returncode} with {result.stdout[:200]!r} / {result.stderr[:200]!r}")


def refuse(root, tool, output, *command):
    before = digest(output) if output.exists() else None
    run(root, tool, *command, "-o", output, reject=True)
    require((digest(output) == before) if before else not os.path.lexists(output),
            f"failed {command[0]} modified {output}")


def write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def project_files(root, engine):
    project = root / "source tree"
    source = write(project, "app/main.bee", b'import "../logic/quote" as q\r\n'
                   b'let n: Int = read_json(next_line())\r\nprint rates.add(q.quote(n))\r\n')
    quote = write(project, "logic/quote.bee", b'import "./base/double" as d\n'
                  b'fn quote(n: Int) -> Int = d.twice(n) + 1\n')
    base = write(project, "logic/base/double.bee", b"fn twice(n: Int) -> Int = n * 2\n")
    provider = write(root, "rates.bee", b"fn add(n: Int) -> Int = n + 4\n")
    library = project / "lib/rates.comb"
    library.parent.mkdir()
    run(root, engine, "build", provider, "--edition", EDITION, "--target", "comb", "-o", library)
    provider.unlink()
    examples = write(project, "checks/provider.json", b'{"rates.add": [{"args": [2], "output": 6}]}\n')
    manifest = write(project, "b.toml", b'[libraries]\nrates = "lib/rates.comb"\n'
                     b'[compatibility]\nexamples = "checks/provider.json"\n')
    write(project, ".env", SECRET)
    write(project, "app/unused.bee", b'print "' + SECRET + b'"\n')
    return project, (source, quote, base, library, examples, manifest)


def controls(root, tool, project, inputs):
    source, quote, base, library, examples, manifest = inputs
    failed = root / "blocked.hive"
    refuse(root, tool, failed, "freeze", root / "missing.bee")
    refuse(root, tool, write(root, "kept.hive", b"existing delivery"), "freeze", source)
    for path in (source, base, library):
        lock = write(path.parent, path.name + ".api-lock.json", b"{}\n")
        refuse(root, tool, failed, "freeze", source)
        lock.unlink()
    for path in (base, library, examples):
        original = path.read_bytes()
        path.unlink()
        refuse(root, tool, failed, "freeze", source)
        path.write_bytes(original)

    # Keep syntax and behavior valid. Only the location of one input changes.
    outside = write(root, "outside.bee", base.read_bytes())
    original = quote.read_bytes()
    quote.write_bytes(original.replace(b"./base/double", b"../../outside"))
    refuse(root, tool, failed, "freeze", source)
    quote.write_bytes(original)
    external_library = write(root, "outside.comb", library.read_bytes())
    original = manifest.read_bytes()
    manifest.write_bytes(original.replace(b"lib/rates.comb", b"../outside.comb"))
    refuse(root, tool, failed, "freeze", source)
    manifest.write_bytes(original)
    alias = project / "external.bee"
    outside_app = write(root, "standalone.bee", b"print 3\n")
    try:
        alias.symlink_to(outside_app)
    except NotImplementedError:
        return False
    except OSError as exc:
        unsupported = exc.errno in (errno.ENOSYS, errno.ENOTSUP, errno.EPERM)
        windows = os.name == "nt" and getattr(exc, "winerror", None) in (1, 50, 1314)
        if not (unsupported or windows):
            raise
        return False
    refuse(root, tool, failed, "freeze", alias)
    alias.unlink()
    for path, target in ((base, outside), (library, external_library)):
        path.unlink()
        path.symlink_to(target)
        refuse(root, tool, failed, "freeze", source)
        path.unlink()
        shutil.copyfile(target, path)
    return True


def inventory(hive, expected):
    with ZipFile(hive) as archive:
        metadata = archive.read("bpack.json")
        require(SECRET not in metadata and SECRET not in archive.comment, "unexpected private metadata")
        manifest = json.loads(metadata)
        target, = manifest["targets"]
        require((target["os"], target["arch"], target["entry"], target["args"]) ==
                ("any", "any", "@bir", ["rebuild/program.comb"]), "expected a portable Comb entry")
        require(manifest["edition"] == EDITION and not manifest["external_requirements"], "unexpected requirements")
        files = {f["path"]: f for f in target["files"]}
        require(len(files) == len(target["files"]) and set(files) == set(expected) | {"rebuild/plan.json"},
                f"unexpected file inventory {sorted(files)}")
        blobs = {"blobs/" + f["sha256"] for f in files.values()}
        require(sorted(archive.namelist()) == sorted(blobs | {"bpack.json"}), "unexpected unlisted payload")
        for path, item in files.items():
            body = archive.read("blobs/" + item["sha256"])
            require(not item["executable"] and SECRET not in body, f"unexpected content or mode for {path}")
            require(len(body) == item["size"] and sha256(body).hexdigest() == item["sha256"],
                    f"incorrect archived bytes for {path}")
            if path in expected:
                require(item["sha256"] == expected[path], f"changed build input {path}")
    return {path: item["sha256"] for path, item in files.items()}


def damaged_recovery(root, engine, tool, hive, files):
    # Rebuild the ZIP and pin it again. Apart from the explicit checksum
    # test, each malformed example still has valid per-member digests.
    with ZipFile(hive) as archive:
        metadata = archive.read("bpack.json")
        inputs = {path: archive.read("blobs/" + pin) for path, pin in files.items()}

    def altered(label, *, remove=None, active=False, plan=None, corrupt=False):
        changed = root / (label + ".hive")
        output = root / (label + ".zip")
        manifest = json.loads(metadata)
        payloads = inputs.copy()
        if remove:
            del payloads["rebuild/" + remove]
        if plan is not None:
            payloads["rebuild/plan.json"] = plan
        if corrupt:
            binary = payloads["rebuild/" + TOOL]
            payloads["rebuild/" + TOOL] = binary[:-1] + bytes([binary[-1] ^ 1])

        target, = manifest["targets"]
        target["files"] = [f for f in target["files"] if f["path"] in payloads]
        blobs = {}
        for item in target["files"]:
            path = item["path"]
            if active and path == "rebuild/" + TOOL:
                item["executable"] = True
            if plan is not None and path == "rebuild/plan.json":
                item.update(size=len(plan), sha256=sha256(plan).hexdigest())
            blobs["blobs/" + item["sha256"]] = payloads[path]
        with ZipFile(changed, "w") as archive:
            for name, body in blobs.items():
                archive.writestr(name, body)
            archive.writestr("bpack.json", json.dumps(manifest, separators=(",", ":")) + "\n")

        pin = digest(changed)
        if label == "repack":
            # The ZIP's physical representation alone cannot explain a rejection.
            run(root, tool, "thaw", "--expect-sha256", pin, changed, "-o", output)
            output.unlink()
        else:
            if corrupt:
                for vm in (engine, tool):
                    run(root, vm, "verify", "--expect-sha256", pin, changed, reject=True)
            refuse(root, tool, output, "thaw", "--expect-sha256", pin, changed)
        changed.unlink()

    altered("repack")
    altered("corrupt", corrupt=True)
    altered("active-tool", active=True)
    altered("missing-plan", remove="plan.json")
    altered("missing-tool", remove=TOOL)
    altered("missing-product", remove="program.comb")
    altered("missing-source", remove="src/app/main.bee")
    altered("missing-project", remove="src/b.toml")
    altered("broken-plan", plan=b'{"unfinished":')
    original = inputs["rebuild/plan.json"]
    plan = json.loads(original)

    def encode(**changes):
        return json.dumps({**plan, **changes}, sort_keys=True, separators=(",", ":")).encode() + b"\n"

    require(original == encode(), "v1 rebuild plan encoding changed")
    altered("bad-source", plan=encode(source="../outside.bee"))
    altered("bad-product", plan=encode(product_sha256=WRONG))
    # Go accepts the last matching field even when the case differs.
    # A case-sensitive reader would instead see the first, escaping path.
    key = b'"source":"src/app/main.bee"'
    require(original.count(key) == 1, "expected exactly one original source field")
    for label, alias in (("folded", b'"SOURCE"'), ("duplicate", b'"source"')):
        ambiguous = b'"source":"../outside.bee",' + alias + b':"src/app/main.bee"'
        altered(label, plan=original.replace(key, ambiguous))
    altered("unknown-field", plan=encode(extra="unexpected"))
    altered("noncanonical", plan=original + b"\n")


def recover(root, output, receipt, files):
    with ZipFile(output) as archive:
        require(sorted(archive.namelist()) == sorted([*files, "BEE-RECOVERY.sha256"]), "incomplete recovery")
        lines = archive.read("BEE-RECOVERY.sha256").decode().splitlines()
        require(f"# Source SHA-256: {receipt}" in lines, "receipt omitted the source Hive pin")
        for path, expected in files.items():
            mode = archive.getinfo(path).external_attr >> 16
            require(not stat.S_ISLNK(mode) and not mode & 0o111, f"recovered active code at {path}")
            body = archive.read(path)
            require(sha256(body).hexdigest() == expected and f"{expected}  {path}" in lines,
                    f"invalid recovery receipt or payload at {path}")
            write(root, path, body)
    rebuild = root / "rebuild"
    plan = json.loads((rebuild / "plan.json").read_bytes())
    require(plan["source"] == "src/app/main.bee" and plan["tool"] == TOOL and plan["edition"] == EDITION,
            "non-relocatable build plan")
    require(plan["product"] == "program.comb" and plan["product_sha256"] == files["rebuild/program.comb"],
            "plan does not identify the approved Comb")
    tool = rebuild / TOOL
    # Only enable execution after matching the original compiler hash.
    if os.name != "nt":
        tool.chmod(0o700)
    run(rebuild, tool, "build", plan["source"], "--target", "comb", "-o", "rebuilt.comb")
    require(digest(rebuild / "rebuilt.comb") == plan["product_sha256"], "reconstructed Comb differs")
    regenerated = root / "rebuilt.hive"
    run(rebuild, tool, "freeze", plan["source"], "-o", regenerated)
    require(digest(regenerated) == receipt, "relocated freeze differs from the original Hive")
    run(rebuild, tool, "run", "--expect-sha256", receipt, regenerated, data=b"-10\n", expect=b"-15\n")


def implicit_project(root, tool):
    source = write(root, "plain/hello.bee", b"print 7\n")
    hive, output = root / "plain.hive", root / "plain.zip"
    run(root, tool, "freeze", source, "-o", hive)
    run(root, tool, "thaw", "--expect-sha256", digest(hive), hive, "-o", output)
    with ZipFile(output) as archive:
        plan = json.loads(archive.read("rebuild/plan.json"))
        require(plan["source"] == "src/hello.bee", "implicit project root differs from source directory")
        project = tomllib.loads(archive.read("rebuild/src/b.toml").decode())
        require(project["language"]["edition"] == EDITION, "unmarked input lost its default edition")
        require(not source.with_name("b.toml").exists(), "freeze modified the original project")


def verify(root, engine, bee):
    producer = root / "builder"
    tool = producer / TOOL
    tool.parent.mkdir(parents=True)
    shutil.copy2(bee, tool)
    implicit_project(producer, tool)
    project, inputs = project_files(producer, engine)
    source = inputs[0]
    expected = {"rebuild/src/" + path.relative_to(project).as_posix(): digest(path) for path in inputs}
    expected["rebuild/" + TOOL] = digest(tool)
    baseline = producer / "expected.comb"
    run(producer, tool, "build", source, "--target", "comb", "-o", baseline)
    expected["rebuild/program.comb"] = digest(baseline)
    symlinks = controls(producer, tool, project, inputs)

    hive, second = root / "first.hive", producer / "second.hive"
    run(producer, tool, "freeze", source, "-o", hive)
    pin = digest(hive)
    frozen_size = hive.stat().st_size
    write(project, ".env", b"changed " + SECRET)
    run(project, tool, "freeze", "app/main.bee", "-o", second)
    require(digest(second) == pin, "two freezes of the same inputs differed")
    files = inventory(hive, expected)
    shutil.rmtree(project)
    for vm in (tool, engine):
        run(root, vm, "verify", "--expect-sha256", pin, hive)
        run(root, vm, "run", "--expect-sha256", pin, hive, data=b"10\n", expect=b"25\n")
        run(root, vm, "run", "--expect-sha256", WRONG, hive, data=b"10\n", reject=True)

    damaged_recovery(root, engine, tool, hive, files)
    output = root / "recovered.zip"
    refuse(root, tool, output, "thaw", "--expect-sha256", WRONG, hive)
    refuse(root, tool, write(root, "kept.zip", b"previous archive"), "thaw", "--expect-sha256", pin, hive)
    run(root, tool, "thaw", "--expect-sha256", pin, hive, "-o", output)
    shutil.rmtree(producer)
    hive.unlink()
    # Make the recipient's ancestor project incompatible with the frozen one.
    write(root, "b.toml", b"invalid project []")
    recover(root, output, pin, files)
    print(json.dumps({"frozen_sha256": pin, "frozen_bytes": frozen_size, "recovered_files": len(files),
                      "byte_identical_rebuild": True, "external_symlinks": "rejected" if symlinks else "unavailable"}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "bee"):
        parser.add_argument("--" + name, type=Path, required=True)
    inputs = {k: path.resolve(strict=True) for k, path in vars(parser.parse_args()).items()}
    with tempfile.TemporaryDirectory(prefix="bee-freeze-") as work:
        verify(Path(work).resolve(), **inputs)


if __name__ == "__main__":
    main()
