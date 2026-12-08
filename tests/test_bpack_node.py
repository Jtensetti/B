"""Preserve npm resolution across installation loss, version drift and cache relocation."""
import json
import shutil
import subprocess

import pytest

from b_lang import bpack_node
from b_lang.bpack_node_launch import open_sealed_worker
from b_lang.types import BError


def package(root, name, js, **fields):
    path = root / "node_modules" / name
    path.mkdir(parents=True)
    (path / "index.cjs").write_text(js)
    (path / "package.json").write_text(json.dumps({"name": name, "version": "1.0.0",
                                                    "main": "index.cjs", **fields}))
    return path


def test_relocated_npm_graph_uses_its_own_node_and_dependencies(tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "process.exit(typeof require('node:module').registerHooks === 'function' ? 0 : 1)"]).returncode:
        pytest.skip("Needs Node with synchronous resolution hooks")
    project = tmp_path / "source"
    top = package(project, "@fixture/math", """
    exports.value = () => require('units').n + require('rates').n;
    exports.external = () => require('unarchived').n;
    """, dependencies={"units": "1", "rates": "1"}, optionalDependencies={"absent": "1"})
    package(project, "rates", "exports.n = require('units').n;", peerDependencies={"units": "1"})
    package(project, "units", "exports.n = 2;")
    package(top, "units", "exports.n = 5;")
    (project / "package-lock.json").write_text('{"lockfileVersion":3}')
    stage = tmp_path / "delivery"
    bpack_node.snapshot(project / "program.bee", stage, ["@fixture/math"])
    assert (stage / "node/app/package-lock.json").read_bytes() == (project / "package-lock.json").read_bytes()
    shutil.rmtree(project)
    # A host package can sit in an ancestor of the relocated bundle.
    package(tmp_path, "unarchived", "exports.n = 99;")
    monkeypatch.setenv("PATH", str(tmp_path / "no-node"))
    monkeypatch.setenv("NODE_OPTIONS", "--require=host-injection-that-does-not-exist")
    monkeypatch.setenv("NODE_PATH", str(tmp_path / "node_modules"))
    with open_sealed_worker(stage) as worker:
        def request(message):
            worker.stdin.write(json.dumps({"target": "@fixture/math", **message}) + "\n")
            worker.stdin.flush()
            return json.loads(worker.stdout.readline())

        try:
            assert request({"op": "load"}) == {"ok": True}
            args = {"op": "call", "args": [], "result": ["Int"]}
            assert request({**args, "member": "value"}) == {"ok": True, "value": 7}
            reply = request({**args, "member": "external"})
            assert not reply["ok"] and "outside sealed npm tree" in reply["error"]
        finally:
            worker.stdin.close()


def test_missing_required_transitive_npm_dependency_is_diagnosed(tmp_path):
    package(tmp_path, "rates", "exports.n = 1", dependencies={"missing": "1"})
    with pytest.raises(BError, match="Missing installed npm dependency missing"):
        bpack_node._packages(tmp_path, ["rates"])


def test_sealing_rejects_nonportable_native_addon(tmp_path):
    src = package(tmp_path, "native-addon", "exports.n = 1")
    (src / "binding.node").write_bytes(b"native")
    with pytest.raises(BError, match="native npm addon"):
        bpack_node._copy_package(src, tmp_path / "out")


def test_builtin_only_snapshot_retains_the_anchor_without_npm_packages(tmp_path, monkeypatch):
    # The archive recreates regular files and their parents. Empty directories
    # are not records, so the guard needs this file even with zero npm packages.
    from pathlib import Path
    monkeypatch.setattr(bpack_node, "_node_executable", lambda: (Path(__file__), "test"))
    stage = tmp_path / "stage"
    bpack_node.snapshot(tmp_path / "app.bee", stage, ["node:path/posix"])
    node = stage / "node"
    metadata = json.loads((node / "snapshot.json").read_bytes())
    assert metadata["packages"] == {}
    assert (node / metadata["anchor"]).is_file()


def test_preview_preserves_import_only_npm_entry_in_hive(tmp_path):
    import os
    from pathlib import Path
    import sys

    from b_lang import native

    pytest.importorskip("PyInstaller")
    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    root = Path(__file__).resolve().parents[1]
    cli = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(root)}
    project = tmp_path / "source"
    esm = package(project, "@fixture/codec", "", type="module",
                  exports={"import": "./entry.mjs"}, dependencies={"prefix-unit": "1"})
    (esm / "entry.mjs").write_text(
        "import { prefix } from 'prefix-unit';\n"
        "import { encode } from './wire.mjs';\n"
        "export const label = text => prefix + encode(text);\n"
        "export function then() { throw new Error('must not assimilate namespace'); }\n"
        "export async function later(text) { return text; }\n"
        "export async function wrong() { return 7; }\n"
        "export async function reject() { throw new Error('test rejection'); }\n"
    )
    (esm / "wire.mjs").write_text("export const encode = s => encodeURIComponent(s);\n")
    dep = package(project, "prefix-unit", "", type="module", exports={"import": "./unit.mjs"})
    (dep / "unit.mjs").write_text("export const prefix = 'unit:';\n")
    source = project / "app.bee"
    import_ = 'use js:"@fixture/codec" as codec\nforeign codec.label(Text) -> Text\n'
    program = import_ + 'print codec.label("a b")\n'
    source.write_text(program)
    req = [str(source), "--strict", "--edition", "0.39-preview"]
    cwd = tmp_path  # Deliberately not the install root.
    subprocess.run([*cli, "check", *req], check=True, cwd=cwd, env=env, timeout=30)
    assert subprocess.check_output([*cli, "run", *req], cwd=cwd, env=env, timeout=30) == b"unit:a%20b\n"
    frozen = subprocess.run([*cli, "run", str(source), "--strict", "--edition", "0.38"],
                            cwd=cwd, env=env, capture_output=True, timeout=30)
    assert frozen.returncode and not frozen.stdout and b"exports" in frozen.stderr, frozen
    tla = package(project, "fixture-hosted-tla", "", type="module",
                  exports={"require": "./shared.js", "import": "./other.js"})
    (tla / "shared.js").write_text("const ready = await Promise.resolve('hosted ready'); export const answer = () => ready; export function then() { throw new Error('must not assimilate namespace'); }\n")
    (tla / "other.js").write_text("export const answer = () => 'wrong condition';\n")
    program += ('foreign codec.later(Text) -> Text\nprint codec.later("x")\n'
                'use js:"fixture-hosted-tla" as tla\nforeign tla.answer() -> Text\nprint tla.answer()\n')
    # A resolved absolute ESM entry needs no hooks for a hosted run.
    # Archived Hive loading still requires hooks to enforce its package graph.
    no_hooks = tmp_path / "no-hooks.cjs"
    no_hooks.write_text("require('node:module').registerHooks = undefined;\n")
    source.write_text('use js:"fixture-hosted-tla" as tla\n'
                      'foreign tla.answer() -> Text\nprint tla.answer()\n')
    assert subprocess.check_output(
        [*cli, "run", *req], cwd=cwd, env={**env, "NODE_OPTIONS": f'--require "{no_hooks}"'}, timeout=30,
    ) == b"hosted ready\n"
    expected = b"unit:a%20b\nx\nhosted ready\n"
    source.write_text(program)
    assert subprocess.check_output([*cli, "run", *req], cwd=cwd, env=env, timeout=30) == expected
    for member, error in (("wrong", b"did not return the declared Text value"),
                          ("reject", b"test rejection")):
        source.write_text(import_ + f"foreign codec.{member}() -> Text\nprint codec.{member}()\n")
        failed = subprocess.run([*cli, "run", *req], cwd=cwd, env=env, capture_output=True, timeout=30)
        assert failed.returncode and not failed.stdout and error in failed.stderr, failed
    source.write_text(program)
    hive = tmp_path / "app.hive"
    subprocess.run([*cli, "build", *req, "--target", "hive", "-o", hive], check=True,
                   cwd=cwd, env=env, timeout=150)
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    package(tmp_path, "prefix-unit", "exports.prefix = 'wrong:';")
    recipient = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache"),
                 "NODE_PATH": str(tmp_path / "node_modules")}
    if os.name == "nt":
        recipient["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run([engine, "run", hive], cwd=cwd, env=recipient, capture_output=True, timeout=60)
    assert result.returncode == 0 and result.stdout == expected and not result.stderr, result

    # The import-only entry still runs behind the same archive resolution guard.
    probe = tmp_path / "guard-source"
    module = package(probe, "@fixture/guard", "", type="module", exports={"import": "./entry.mjs"})
    (module / "entry.mjs").write_text("import 'unarchived'; export const label = () => 'no';\n")
    package(tmp_path, "unarchived", "exports.value = 'should not load';")
    stage = tmp_path / "guard-delivery"
    bpack_node.snapshot(probe / "app.bee", stage, ["@fixture/guard"], edition="0.39-preview")
    with open_sealed_worker(stage) as worker:
        worker.stdin.write('{"target":"@fixture/guard","op":"load"}\n')
        worker.stdin.flush()
        rejected = json.loads(worker.stdout.readline())
        assert not rejected["ok"] and "outside sealed npm tree" in rejected["error"], rejected


def test_preview_npm_optional_undefined_matches_typescript_declaration(tmp_path):
    import os
    from pathlib import Path
    import sys

    from b_lang import native

    pytest.importorskip("PyInstaller")
    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    root = Path(__file__).resolve().parents[1]
    cli = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(root)}
    project = tmp_path / "source"
    npm = package(project, "fixture-lookups", """
        exports.find = key => ({a: 'value', b: null})[key];
        exports.values = () => ({items: [undefined, 'present', null]});
        exports.bad = () => undefined;
    """, types="index.d.ts")
    (npm / "index.d.ts").write_text("""
        export declare function find(key: string): string | undefined;
        export declare function bad(): string;
    """)
    source = project / "app.bee"
    import_ = 'use js:"fixture-lookups" as lookups\n'
    program = import_ + (
        'foreign lookups.values() -> Dict[Text,List[Option[Text]]]\n'
        'let found: Option[Text] = lookups.find("a")\n'
        'print found ?? "absent"\n'
        'print lookups.find("missing") ?? "absent"\n'
        'print lookups.find("b") ?? "absent"\n'
        'print write_typed_json(lookups.values())\n'
    )
    expected = b'value\nabsent\nabsent\n{"items": [null, "present", null]}\n'
    source.write_text(program)
    req = [str(source), "--strict", "--edition", "0.39-preview"]
    cwd = tmp_path
    assert subprocess.check_output([*cli, "run", *req], cwd=cwd, env=env, timeout=30) == expected
    frozen = subprocess.run([*cli, "run", *req[:-1], "0.38"], cwd=cwd, env=env, capture_output=True, timeout=30)
    assert frozen.returncode and b"did not return the declared Text value" in frozen.stderr, frozen
    source.write_text(import_ + 'print lookups.bad()\n')
    wrong = subprocess.run([*cli, "run", *req], cwd=cwd, env=env, capture_output=True, timeout=30)
    assert wrong.returncode and not wrong.stdout and b"did not return the declared Text value" in wrong.stderr, wrong
    source.write_text(program)
    hive = tmp_path / "option.hive"
    subprocess.run([*cli, "build", *req, "--target", "hive", "-o", hive], check=True,
                   cwd=cwd, env=env, timeout=150)
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    recipient = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        recipient["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run([engine, "run", hive], cwd=cwd, env=recipient, capture_output=True, timeout=60)
    assert result.returncode == 0 and result.stdout == expected and not result.stderr, result


def test_preview_node_only_option_replays_without_python(tmp_path):
    import os
    from pathlib import Path
    import sys
    from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

    from b_lang import native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    root = Path(__file__).resolve().parents[1]
    cli = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(root)}
    project = tmp_path / "source"
    npm = package(project, "fixture-lookups", """
        exports.find = key => ({present: '', empty: null})[key];
        exports.bad = () => undefined;
    """, types="index.d.ts")
    (npm / "index.d.ts").write_text("""
        export declare function find(key: string): string | undefined;
        export declare function bad(): string;
    """)
    source = project / "app.bee"
    import_ = 'use js:"fixture-lookups" as lookups\n'
    good = import_ + (
        'print lookups.find("present") ?? "missing"\n'
        'print lookups.find("missing") ?? "missing"\n'
        'print lookups.find("empty") ?? "missing"\n'
    )
    archives = {}
    for key, edition, program in (
        ("preview", "0.39-preview", good),
        ("compact", "0.39-preview", good),
        ("frozen", "0.38", good),
        ("bad", "0.39-preview", import_ + "print lookups.bad()\n"),
    ):
        source.write_text(program)
        archive = tmp_path / f"{key}.hive"
        storage = ["--storage", "compact"] if key == "compact" else []
        subprocess.run([*cli, "build", source, "--edition", edition, "--target", "hive", "--node-only", *storage,
                        "-o", archive], cwd=tmp_path, env=env, check=True, timeout=90)
        archives[key] = archive
    manifests = {}
    for key in ("preview", "compact"):
        with ZipFile(archives[key]) as archive:
            manifest = manifests[key] = json.loads(archive.read("bpack.json"))
            for target in manifest["targets"]:
                assert target["entry"].startswith("node/bin/node")
                assert all(file["path"].startswith("node/") for file in target["files"])
                node = next(file for file in target["files"] if file["path"] == target["entry"])
                if node["size"] >= 1024 * 1024:
                    expected = ZIP_DEFLATED if key == "compact" else ZIP_STORED
                    assert archive.getinfo("blobs/" + node["sha256"]).compress_type == expected
    assert manifests["preview"]["targets"] == manifests["compact"]["targets"]
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    for key, archive in archives.items():
        recipient = {**({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
                     "PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / f"{key}-cache")}
        run = subprocess.run([engine, "run", archive], cwd=tmp_path, env=recipient, capture_output=True,
                             timeout=60)
        if key in ("preview", "compact"):
            assert (run.returncode, run.stdout, run.stderr) == (0, b"\nmissing\nmissing\n", b""), run
        else:
            assert run.returncode and b"Expected Text at Bee boundary" in run.stderr, run


def test_preview_node_only_import_condition_with_transitive_esm(tmp_path):
    import os
    from pathlib import Path
    import sys
    from zipfile import ZipFile

    from b_lang import native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    root = Path(__file__).resolve().parents[1]
    cli = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(root)}
    project = tmp_path / "source"
    esm = package(project, "fixture-modern", "", type="module", exports={"import": "./entry.mjs"})
    (esm / "package.json").write_text(json.dumps({"name": "fixture-modern", "version": "1.0.0",
        "type": "module", "exports": {"import": "./entry.mjs"}, "dependencies": {"fixture-prefix": "1"}}))
    (esm / "entry.mjs").write_text(
        "import { prefix } from 'fixture-prefix';\n"
        "export const label = v => v === '' ? undefined : prefix + encodeURIComponent(v);\n"
        "export function then() { throw new Error('must not assimilate namespace'); }\n"
        "export async function later() { return 'later'; }\n"
        "export async function empty() { return undefined; }\n"
        "export async function wrong() { return 7; }\n"
        "export async function reject() { throw new Error('test rejection'); }\n"
        "export function pending() { return new Promise(() => {}); }\n")
    dep = package(project, "fixture-prefix", "", type="module", exports={"import": "./prefix.mjs"})
    (dep / "prefix.mjs").write_text("export const prefix = 'unit:';\n")
    cjs = package(project, "fixture-cjs", "exports.label = v => 'cjs:' + v;")
    assert cjs.is_dir()
    tla = package(project, "fixture-direct-tla", "",
                  exports={"require": "./shared.mjs", "import": "./other.mjs"})
    (tla / "shared.mjs").write_text(
        "const ready = await Promise.resolve('direct ready');\n"
        "export function then() { throw new Error('must not assimilate namespace'); }\n"
        "const api = {answer: () => ready}; export {api as 'module.exports'};\n")
    (tla / "other.mjs").write_text("export const answer = () => 'wrong condition';\n")
    source = project / "app.bee"
    import_ = 'use js:"fixture-modern" as modern\n'
    good = import_ + (
        'use js:"fixture-cjs" as cjs\nforeign modern.label(Text) -> Option[Text]\n'
        'foreign cjs.label(Text) -> Text\nprint modern.label("a b") ?? "none"\n'
        'print modern.label("") ?? "none"\nprint cjs.label("works")\n'
        'use js:"fixture-direct-tla" as tla\nforeign tla.answer() -> Text\nprint tla.answer()\n'
    )
    archives = {}
    succeed = good + ('foreign modern.later() -> Text\nforeign modern.empty() -> Option[Text]\n'
                      'print cjs.label(modern.later())\nprint modern.empty() ?? "missing"\n')
    cases = {"normal": good, "async": succeed}
    for name in ("wrong", "reject", "pending"):
        cases[name] = import_ + f"foreign modern.{name}() -> Text\nprint modern.{name}()\nprint \"not reached\"\n"
    for key, program in cases.items():
        source.write_text(program)
        archive = tmp_path / f"{key}.hive"
        subprocess.run([*cli, "build", source, "--edition", "0.39-preview", "--target", "hive", "--node-only",
                        "-o", archive], cwd=tmp_path, env=env, check=True, timeout=100)
        archives[key] = archive
    with ZipFile(archives["normal"]) as zipped:
        manifest = json.loads(zipped.read("bpack.json"))
        for t in manifest["targets"]:
            assert t["entry"].startswith("node/bin/node")
            assert all(f["path"].startswith("node/") for f in t["files"])
            assert any(f["path"].endswith("fixture-prefix/prefix.mjs") for f in t["files"])
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    for key, archive in archives.items():
        recipient = {**({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
                     "PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
        run = subprocess.run([engine, "run", archive], cwd=tmp_path, env=recipient, capture_output=True,
                             timeout=60)
        if key == "normal":
            assert (run.returncode, run.stdout, run.stderr) == (0, b"unit:a%20b\nnone\ncjs:works\ndirect ready\n", b""), run
        elif key == "async":
            assert (run.returncode, run.stdout, run.stderr) == (
                0, b"unit:a%20b\nnone\ncjs:works\ndirect ready\ncjs:later\nmissing\n", b""), run
        else:
            error = {"wrong": b"Expected Text at Bee boundary", "reject": b"test rejection",
                     "pending": b"Node request timed out"}[key]
            assert run.returncode == 1 and not run.stdout and error in run.stderr, run


def test_preview_node_only_fatal_error_exits_with_active_library_timer(tmp_path):
    import os
    from pathlib import Path
    import sys

    from b_lang import native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    root = Path(__file__).resolve().parents[1]
    project = tmp_path / "source"
    package(project, "fixture-timer", "exports.label = () => { setInterval(() => {}, 1000); return 42; };")
    source = project / "app.bee"
    source.write_text('use js:"fixture-timer" as timer\nforeign timer.label() -> Text\nprint timer.label()\n')
    archive = tmp_path / "timer.hive"
    subprocess.run([sys.executable, "-m", "b_lang.cli", "build", source, "--edition", "0.39-preview",
                    "--target", "hive", "--node-only", "-o", archive], cwd=tmp_path,
                   env={**os.environ, "PYTHONPATH": str(root)}, check=True, timeout=100)
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    recipient = {**({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
                 "PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    subprocess.run([engine, "prepare", archive], cwd=tmp_path, env=recipient, check=True, timeout=60)
    # Give a prepared package ample time to start, but never let a timer hold it open.
    run = subprocess.run([engine, "run", archive], cwd=tmp_path, env=recipient,
                         capture_output=True, timeout=8)
    assert run.returncode == 1 and not run.stdout and b"Expected Text at Bee boundary" in run.stderr, run


@pytest.mark.parametrize("lock_version", [2, 3])
def test_preview_npm_lock_version_checks_the_installed_transitive_path(tmp_path, monkeypatch, lock_version):
    from pathlib import Path
    monkeypatch.setattr(bpack_node, "_node_executable", lambda: (Path(__file__), "test"))
    root = tmp_path / "source"
    top = package(root, "codec", "exports.x = () => require('units').n;",
                  dependencies={"units": "^1"})
    package(top, "units", "exports.n = 7;", version="1.2.0")
    package(root, "units", "exports.n = 9;", version="1.3.0")
    lock_path = root / "package-lock.json"
    nested = "node_modules/codec/node_modules/units"
    lock = {"lockfileVersion": lock_version, "packages": {
        "node_modules/codec": {"version": "1.0.0"},
        nested: {"version": "1.1.0"},
        "node_modules/units": {"version": "1.4.0"},
    }}
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(BError, match=r"node_modules/codec/node_modules/units at 1\.1\.0.*1\.2\.0"):
        bpack_node.snapshot(root / "app.bee", tmp_path / "stale", ["codec"], edition="0.39-preview")
    lock["packages"][nested]["version"] = "1.2.0"
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    bpack_node.snapshot(root / "app.bee", tmp_path / "ok", ["codec"], edition="0.39-preview")
    assert (tmp_path / "ok/node/app/package-lock.json").read_bytes() == lock_path.read_bytes()
    assert not (tmp_path / "ok/node/app/node_modules/units").exists()


def test_preview_node_only_api_lock_uses_the_copied_runtime(tmp_path, monkeypatch):
    from pathlib import Path
    from zipfile import ZipFile

    from b_lang import bpack_node_only, qualification
    from b_lang import native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    edition = "0.39-preview"
    project = tmp_path / "source"
    module = package(project, "fixture-locked", "", type="module", exports={"import": "./entry.mjs"})
    entry = module / "entry.mjs"
    first = "export async function label(value) { return value + ':approved'; }\n"
    entry.write_text(first, encoding="utf-8")
    source = project / "app.bee"
    source.write_text('use js:"fixture-locked" as fixture\n'
                      'foreign fixture.label(Text) -> Text\nprint fixture.label("paid")\n')
    lock = qualification.for_edition(source, {"js:fixture-locked.label": [["paid"]]}, edition)
    lock_file = qualification.sidecar(source)
    qualification.write_lock(lock_file, lock)
    original_lock = lock_file.read_bytes()
    with pytest.raises(BError, match="API locks require edition 0.39-preview"):
        bpack_node_only.build(source, tmp_path / "historical.hive", "0.38")
    approved = tmp_path / "approved.hive"
    bpack_node_only.build(source, approved, edition)
    approved_bytes = approved.read_bytes()

    snapshot = bpack_node.snapshot

    # Keep the source installation approved; change only the staged copy.
    def changed(*args, **kwargs):
        snapshot(*args, **kwargs)
        staged_entry, = args[1].glob("node/app/**/fixture-locked/entry.mjs")
        staged_entry.write_text(first.replace(":approved", ":changed"), encoding="utf-8")

    monkeypatch.setattr(bpack_node, "snapshot", changed)
    with pytest.raises(BError, match=r'E_API_BEHAVIOR: js:fixture-locked.label.*observed "paid:changed"'):
        bpack_node_only.build(source, approved, edition)
    assert approved.read_bytes() == approved_bytes
    assert lock_file.read_bytes() == original_lock
    assert entry.read_text() == first

    def exited(*args, **kwargs):
        snapshot(*args, **kwargs)
        staged_entry, = args[1].glob("node/app/**/fixture-locked/entry.mjs")
        staged_entry.write_text("export function label() { process.exit(0); }\n", encoding="utf-8")

    monkeypatch.setattr(bpack_node, "snapshot", exited)
    absent = tmp_path / "absent.hive"
    with pytest.raises(BError, match="exited before verifying"):
        bpack_node_only.build(source, absent, edition)
    assert not absent.exists()

    def generates_file(*args, **kwargs):
        snapshot(*args, **kwargs)
        staged_entry, = args[1].glob("node/app/**/fixture-locked/entry.mjs")
        staged_entry.write_text(
            "import {writeFileSync} from 'node:fs';\n"
            "writeFileSync(new URL('./initialization.txt', import.meta.url), 'generated');\n" + first,
            encoding="utf-8",
        )

    monkeypatch.setattr(bpack_node, "snapshot", generates_file)
    with pytest.raises(BError, match="Copied Node files changed"):
        bpack_node_only.build(source, absent, edition)
    assert not absent.exists()

    lock["operations"]["js:fixture-locked.label"]["calls"][0] = {"args": ["paid"], "error": "NodeError"}
    qualification.write_lock(lock_file, lock)
    with pytest.raises(BError, match="supported return-value examples"):
        bpack_node_only.build(source, absent, edition)
    assert not absent.exists()

    with ZipFile(approved) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        assert all(not f["path"].endswith("api-result") and not f["path"].endswith(".api-lock.json")
                   for target in manifest["targets"] for f in target["files"])
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    result = subprocess.run([engine, "run", approved], cwd=tmp_path, capture_output=True, timeout=30)
    assert result.returncode == 0 and result.stdout == b"paid:approved\n" and not result.stderr, result


def test_preview_node_only_integer_map_chain_and_api_lock(tmp_path, capfd):
    import os
    from pathlib import Path

    from b_lang import bpack_node_only, native, qualification

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    edition = "0.39-preview"
    project = tmp_path / "source"
    module = package(project, "fixture-counts", """
        exports.counts = () => ({'south': 2, other: 1});
        exports.bump = map => ++map['south'];
        exports.bad = () => ({other: 'wrong'});
        exports.accessor = () => ({ get other() { throw Error('getter called'); } });
    """)
    source = project / "app.bee"
    imports = 'use js:"fixture-counts" as counts\n'
    program = imports + (
        'foreign counts.counts() -> Dict[Text,Int]\n'
        'foreign counts.bump(Dict[Text,Int]) -> Int\n'
        'let result = counts.counts()\n'
        'print counts.bump(result)\n'
        'print result["south"] ?? 0\n'
        'print result["absent"] ?? 0\n'
        'print counts.bump({"south": 4})\n'
    )
    source.write_text(program, encoding="utf-8")
    lock = qualification.for_edition(source, {
        "js:fixture-counts.counts": [[]],
        "js:fixture-counts.bump": [[{"south": 2}]],
    }, edition)
    qualification.write_lock(qualification.sidecar(source), lock)
    approved = tmp_path / "approved.hive"
    bpack_node_only.build(source, approved, edition)

    entry = module / "index.cjs"
    original = entry.read_text()
    # Map equality is independent of property enumeration order.
    entry.write_text(original.replace("{'south': 2, other: 1}", "{other: 1, 'south': 2}"), encoding="utf-8")
    bpack_node_only.build(source, tmp_path / "reordered.hive", edition)
    stable = approved.read_bytes()
    entry.write_text(original.replace("other: 1", "other: 9"), encoding="utf-8")
    with pytest.raises(BError, match=r"E_API_BEHAVIOR: js:fixture-counts.counts"):
        bpack_node_only.build(source, approved, edition)
    assert approved.read_bytes() == stable

    qualification.sidecar(source).unlink()
    source.write_text(program.replace('counts.bump(result)', 'counts.bump("wrong")'), encoding="utf-8")
    with pytest.raises(BError, match="Strict type checking failed"):
        bpack_node_only.build(source, tmp_path / "wrong.hive", edition)
    assert "expected Dict[Text, Int], got Text" in capfd.readouterr().err
    engine = Path(native.engine()).resolve()
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    bad_hives = []
    for name in ("bad", "accessor"):
        source.write_text(imports + f'foreign counts.{name}() -> Dict[Text,Int]\n'
                          f'let result = counts.{name}()\nprint result["other"] ?? 0\n', encoding="utf-8")
        hive = tmp_path / f"{name}.hive"
        bpack_node_only.build(source, hive, edition)
        bad_hives.append(hive)
    shutil.rmtree(project)
    result = subprocess.run([engine, "run", approved], cwd=tmp_path, env=env, capture_output=True, timeout=60)
    assert result.returncode == 0 and result.stdout == b"3\n2\n0\n5\n" and not result.stderr, result
    for hive in bad_hives:
        result = subprocess.run([engine, "run", hive], cwd=tmp_path, env=env, capture_output=True, timeout=60)
        assert result.returncode and not result.stdout and b"Expected" in result.stderr, result
        assert b"getter called" not in result.stderr


def test_preview_node_only_text_and_flag_maps_keep_types_and_approval(tmp_path, capfd):
    import os
    from pathlib import Path

    from b_lang import bpack_node_only, native, qualification

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    edition = "0.39-preview"
    project = tmp_path / "source"
    module = package(project, "fixture-switches", """
        exports.flags = () => ({sweden: false, finland: true});
        exports.labels = () => ({sweden: 'Återställ', finland: ''});
        exports.choose = (flags, labels) => {
            const original = labels.sweden;
            flags.sweden = true;
            labels.sweden = 'changed';
            return original;
        };
        exports.bad = () => ({sweden: 1});
        exports.badLabel = () => ({sweden: false});
        exports.accessor = () => ({ get sweden() { throw Error('getter called'); } });
    """)
    source = project / "app.bee"
    imports = 'use js:"fixture-switches" as config\n'
    program = imports + (
        'foreign config.flags() -> Dict[Text,Bool]\n'
        'foreign config.labels() -> Dict[Text,Text]\n'
        'foreign config.choose(Dict[Text,Bool], Dict[Text,Text]) -> Text\n'
        'let flags = config.flags()\n'
        'let labels = config.labels()\n'
        'print config.choose(flags, labels)\n'
        'print flags["sweden"] ?? true\n'
        'print flags["absent"] ?? true\n'
        'print labels["sweden"] ?? "missing"\n'
        'print labels["finland"] ?? "missing"\n'
        'print labels["absent"] ?? "missing"\n'
        'print config.choose({"sweden": true}, {"sweden": "local"})\n'
    )
    source.write_text(program, encoding="utf-8")
    lock = qualification.for_edition(source, {
        "js:fixture-switches.flags": [[]],
        "js:fixture-switches.labels": [[]],
        "js:fixture-switches.choose": [[{"sweden": False}, {"sweden": "Återställ"}]],
    }, edition)
    qualification.write_lock(qualification.sidecar(source), lock)
    approved = tmp_path / "approved.hive"
    bpack_node_only.build(source, approved, edition)
    stable = approved.read_bytes()

    entry = module / "index.cjs"
    original = entry.read_text()
    entry.write_text(original.replace("sweden: false, finland: true", "finland: true, sweden: false"))
    bpack_node_only.build(source, tmp_path / "reordered.hive", edition)
    entry.write_text(original.replace("sweden: false", "sweden: true"))
    with pytest.raises(BError, match=r"E_API_BEHAVIOR: js:fixture-switches.flags"):
        bpack_node_only.build(source, approved, edition)
    assert approved.read_bytes() == stable

    qualification.sidecar(source).unlink()
    source.write_text(program.replace('config.choose(flags, labels)', 'config.choose(labels, flags)'), encoding="utf-8")
    with pytest.raises(BError, match="Strict type checking failed"):
        bpack_node_only.build(source, tmp_path / "wrong.hive", edition)
    assert "expected Dict[Text, Bool], got Dict[Text, Text]" in capfd.readouterr().err

    engine = Path(native.engine()).resolve()
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    bad_hives = []
    for name, value_type, fallback in (("bad", "Bool", "false"), ("accessor", "Bool", "false"),
                                        ("badLabel", "Text", '"missing"')):
        source.write_text(imports + f'foreign config.{name}() -> Dict[Text,{value_type}]\n'
                          f'let result = config.{name}()\nprint result["sweden"] ?? {fallback}\n', encoding="utf-8")
        hive = tmp_path / f"{name}.hive"
        bpack_node_only.build(source, hive, edition)
        bad_hives.append(hive)
    shutil.rmtree(project)
    result = subprocess.run([engine, "run", approved], cwd=tmp_path, env=env, capture_output=True, timeout=60)
    assert (result.returncode, result.stdout, result.stderr) == (
        0, "Återställ\nFalse\nTrue\nÅterställ\n\nmissing\nlocal\n".encode(), b"",
    ), result
    for hive in bad_hives:
        result = subprocess.run([engine, "run", hive], cwd=tmp_path, env=env, capture_output=True, timeout=60)
        assert result.returncode and not result.stdout and b"Expected" in result.stderr, result
        assert b"getter called" not in result.stderr


def test_preview_workflow_cases_stop_composed_npm_drift(tmp_path, capsys):
    import os
    from zipfile import ZipFile

    from b_lang import bpack_node_only, native, qualification
    from b_lang.cli import main

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    edition = "0.39-preview"
    project = tmp_path / "source"
    javascript = """
        exports.counts = token => ({first: 1, second: token.length});
        exports.values = map => Object.values(map);
        exports.join = list => list.join(',');
    """
    module = package(project, "fixture-workflow", javascript)
    source = project / "app.bee"
    source.write_text(
        'use js:"fixture-workflow" as steps\n'
        'foreign steps.counts(Text) -> Dict[Text,Int]\n'
        'foreign steps.values(Dict[Text,Int]) -> List[Int]\n'
        'foreign steps.join(List[Int]) -> Text\n'
        'let count_map = steps.counts(read_input())\n'
        'print steps.join(steps.values(count_map))\n',
        encoding="utf-8",
    )
    lock = qualification.for_edition(source, {
        "js:fixture-workflow.counts": [["ab"], ["xyz"]],
        "js:fixture-workflow.values": [[{"first": 1, "second": 2}]],
        "js:fixture-workflow.join": [[[1, 2]]],
    }, edition)
    qualification.write_lock(qualification.sidecar(source), lock)
    cases = tmp_path / "approval.json"
    cases.write_text(json.dumps([{"stdin": "ab", "stdout": "1,2\n"},
                                 {"stdin": "xyz", "stdout": "1,3\n"}]), encoding="utf-8")
    initial_cases = cases.read_bytes()
    hive = tmp_path / "approved.hive"
    assert main(["build", str(source), "--target", "hive", "--node-only", "--edition", edition,
                 "--workflow-cases", str(cases), "-o", str(hive)]) == 0
    original = hive.read_bytes()
    with ZipFile(hive) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        assert not any(f["path"].endswith(("cases.json", ".api-lock.json")) for t in manifest["targets"] for f in t["files"])

    # Every per-function example still passes. Only the composed output differs.
    (module / "index.cjs").write_text(javascript.replace("{first: 1, second: token.length}",
                                                         "{second: token.length, first: 1}"), encoding="utf-8")
    bpack_node_only.build(source, tmp_path / "per-call-only.hive", edition)
    assert main(["build", str(source), "--target", "hive", "--node-only", "--edition", edition,
                 "--workflow-cases", str(cases), "-o", str(hive)]) == 1
    assert "E_WORKFLOW_BEHAVIOR: case 1: stdout did not match" in capsys.readouterr().err
    assert hive.read_bytes() == original and cases.read_bytes() == initial_cases

    engine = native.engine()
    shutil.rmtree(project)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run([engine, "run", hive], input=b"ab", env=env, capture_output=True, timeout=60)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"1,2\n", b""), result


@pytest.mark.parametrize("data", [
    b"[]", b'[{"stdin":"a","stdout":"b","stdout":"c"}]',
    b'[{"stdin":1,"stdout":"b"}]', b'[{"stdin":"\\ud800","stdout":""}]',
])
def test_preview_workflow_rejects_malformed_cases(tmp_path, data):
    from b_lang import bpack_node_only

    path = tmp_path / "malformed.json"
    path.write_bytes(data)
    with pytest.raises(BError, match="E_WORKFLOW_CASES"):
        bpack_node_only._load_workflow(path)


@pytest.mark.parametrize(("body", "reason"), [
    ("console.error('unexpected'); return 'ok';", "wrote to stderr"),
    ("return 'x'.repeat(70000);", "exceeded the output limit"),
    ("require('node:fs').writeFileSync(__dirname + '/test-output.txt', 'changed'); return 'ok';",
     "Copied Node files changed"),
])
def test_preview_workflow_rejects_bad_process_or_changed_stage(tmp_path, body, reason):
    from b_lang import bpack_node_only

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    project = tmp_path / "source"
    package(project, "fixture-workflow", "exports.message = () => {" + body + "};")
    source = project / "app.bee"
    source.write_text('use js:"fixture-workflow" as steps\n'
                      'foreign steps.message() -> Text\nprint steps.message()\n', encoding="utf-8")
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"stdin": "", "stdout": "ok\n"}]), encoding="utf-8")
    out = tmp_path / "never.hive"
    with pytest.raises(BError, match=reason):
        bpack_node_only.build(source, out, "0.39-preview", workflow_cases=cases)
    assert not out.exists()


def test_preview_node_byte_array_results_cross_both_boundaries(tmp_path, monkeypatch):
    import os
    import sys
    from pathlib import Path

    from b_lang import bpack_node_only, native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    edition = "0.39-preview"
    project = tmp_path / "source"
    package(project, "fixture-binary", """
        exports.octets = () => {
            const view = Uint8Array.of(90, 0, 128, 255, 91).subarray(1, 4);
            Object.defineProperty(view, Symbol.iterator, {
                get() { throw Error('iterator should not run'); }
            });
            return view;
        };
        exports.buffer = () => Promise.resolve(Buffer.from([65, 0, 66]));
        exports.empty = () => new Uint8Array(0);
        exports.wide = () => new Uint16Array([257]);
        exports.fake = () => Object.create(Uint8Array.prototype);
        exports.asText = xs => {
            if (!Array.isArray(xs)) throw Error('expected a plain Bee list');
            return xs.join(',');
        };
    """)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    source = project / "binary.bee"
    prefix = ('use js:"fixture-binary" as b\n'
              'foreign b.asText(List[Int]) -> Text\n')
    engine = native.engine()
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    hives = {}
    for name in ("octets", "buffer", "empty", "wide", "fake"):
        source.write_text(prefix + f'foreign b.{name}() -> List[Int]\nprint b.asText(b.{name}())\n',
                          encoding="utf-8")
        hosted = subprocess.run([sys.executable, "-m", "b_lang.cli", "run", source, "--strict",
                                 "--edition", edition], cwd=project, capture_output=True, timeout=45)
        expected = {"octets": b"0,128,255\n", "buffer": b"65,0,66\n", "empty": b"\n"}.get(name)
        if expected is None:
            assert hosted.returncode != 0 and hosted.stdout == b"" and b"declared List" in hosted.stderr, hosted
        else:
            assert (hosted.returncode, hosted.stdout, hosted.stderr) == (0, expected, b""), hosted
        path = tmp_path / (name + ".hive")
        bpack_node_only.build(source, path, edition)
        hives[name] = (path, expected)

    shutil.rmtree(project)
    for name, (hive, expected) in hives.items():
        result = subprocess.run([engine, "run", hive], env=env, capture_output=True, timeout=60)
        if expected is None:
            assert result.returncode != 0 and result.stdout == b"" and b"Expected List[Int]" in result.stderr, result
        else:
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result


def test_preview_node_only_text_concatenates_in_source_order(tmp_path, monkeypatch):
    import os
    from pathlib import Path
    import sys

    from b_lang import bpack_node_only, native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    project = tmp_path / "source"
    package(project, "fixture-text-order", """
        let order = [];
        exports.first = async () => {
            await Promise.resolve();
            order.push("first");
            return "räk";
        };
        exports.second = () => {
            if (order.join(",") !== "first") throw Error("wrong order");
            order.push("second");
            return "smörgås 🐝";
        };
        exports.order = () => order.join(",");
        exports.integer = () => 4;
    """)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    src = project / "label.bee"
    imports = 'use js:"fixture-text-order" as labels\n'
    src.write_text(imports + '''
foreign labels.first() -> Text
foreign labels.second() -> Text
foreign labels.order() -> Text
let whole: Text = labels.first() + ("" + labels.second())
print whole + "!"
print labels.order()
''', encoding="utf-8")
    preview = tmp_path / "preview.hive"
    bpack_node_only.build(src, preview, "0.39-preview")
    frozen = tmp_path / "frozen.hive"
    with pytest.raises(BError, match="Unsupported expression add"):
        bpack_node_only.build(src, frozen, "0.38")
    assert not frozen.exists()
    src.write_text(imports + 'foreign labels.integer() -> Int\nprint labels.integer() + 1\n', encoding="utf-8")
    rejected = tmp_path / "not-text.hive"
    with pytest.raises(BError, match="Unsupported expression add"):
        bpack_node_only.build(src, rejected, "0.39-preview")
    assert not rejected.exists()
    engine = native.engine()
    shutil.rmtree(project)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run([engine, "run", preview], cwd=tmp_path, env=env, capture_output=True, timeout=60)
    assert (result.returncode, result.stdout, result.stderr) == (
        0, "räksmörgås 🐝!\nfirst,second\n".encode(), b""), result


def test_preview_node_only_roundtrips_typed_float_views(tmp_path, monkeypatch):
    import os
    import sys
    from pathlib import Path

    from b_lang import bpack_node_only, native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    project = tmp_path / "source"
    package(project, "fixture-float-views", """
        exports.view = mode => {
            switch (mode) {
            case "single": {
                const v = Float32Array.of(9, 0.1, -0, -2.25, 8).subarray(1, 4);
                Object.defineProperty(v, Symbol.iterator, {
                    get() { throw Error('iterator must not run'); }
                });
                return Promise.resolve(v);
            }
            case "double": return new Float64Array([0.1, -0, Number.MIN_VALUE]);
            case "plain": return [0.125, -0, 42];
            case "empty": return new Float32Array(0);
            case "notfinite": return new Float32Array([1, NaN]);
            case "infinite": return new Float64Array([Infinity]);
            case "wide": return new Int32Array([1, 2]);
            default: return [0.1, "not a number"];
            }
        };
        exports.mutate = xs => { xs[0] = 123; return true; };
        exports.asText = xs => {
            if (!Array.isArray(xs)) throw Error('expected a Bee list');
            return xs.map(x => Object.is(x, -0) ? '-zero' : String(x)).join('|');
        };
    """)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    edition = "0.39-preview"
    source = project / "measure.bee"
    source.write_text('''use js:"fixture-float-views" as f
foreign f.view(Text) -> List[Float]
foreign f.mutate(List[Float]) -> Bool
foreign f.asText(List[Float]) -> Text
let xs: List[Float] = f.view(read_input())
let mutation_done: Bool = f.mutate(xs)
print f.asText(xs)
''', encoding="utf-8")
    hive = tmp_path / "measure.hive"
    bpack_node_only.build(source, hive, edition)
    frozen = tmp_path / "frozen.hive"
    with pytest.raises(BError):
        bpack_node_only.build(source, frozen, "0.38")
    assert not frozen.exists()
    expected = {"single": b"0.10000000149011612|-zero|-2.25\n",
                "double": b"0.1|-zero|5e-324\n", "plain": b"0.125|-zero|42\n", "empty": b"\n",
                "notfinite": None, "infinite": None, "wide": None, "mixed": None}
    for mode, output in expected.items():
        got = subprocess.run([sys.executable, "-m", "b_lang.cli", "run", source, "--strict", "--edition", edition],
                             cwd=project, input=mode.encode(), capture_output=True, timeout=45)
        if output is None:
            assert got.returncode and not got.stdout and b"declared" in got.stderr, got
        else:
            assert (got.returncode, got.stdout, got.stderr) == (0, output, b""), got
    engine = native.engine()
    shutil.rmtree(project)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    for mode, output in expected.items():
        got = subprocess.run([engine, "run", hive], env=env, input=mode.encode(),
                             capture_output=True, timeout=60)
        if output is None:
            assert got.returncode and not got.stdout and b"Expected " in got.stderr, got
        else:
            assert (got.returncode, got.stdout, got.stderr) == (0, output, b""), got


def test_preview_node_only_roundtrips_boolean_lists(tmp_path, monkeypatch):
    import os
    import sys
    from pathlib import Path

    from b_lang import bpack_node_only, native

    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))
    if shutil.which("node") is None:
        pytest.skip("Needs Node")
    project = tmp_path / "source"
    package(project, "fixture-flags", """
        exports.values = mode => {
            switch (mode) {
            case 'flags': return [false, true];
            case 'empty': return [];
            case 'optional': return [false, undefined, null, true];
            case 'hole': return [, false];
            case 'accessor': return Object.defineProperty([true], '0', {get() { throw Error('getter was executed'); }});
            case 'bad': return [false, 1];
            default: return [false, true];
            }
        };
        exports.reverse = list => list.reverse();
        exports.render = list => list.map(x => x === null ? 'missing' : String(x)).join('|');
    """)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    edition = "0.39-preview"
    source = project / "flags.bee"
    def program(typ):
        return f'''use js:"fixture-flags" as f
foreign f.values(Text) -> {typ}
foreign f.reverse({typ}) -> {typ}
foreign f.render({typ}) -> Text
let original: {typ} = f.values(read_input())
let reversed: {typ} = f.reverse(original)
print f.render(original)
print f.render(reversed)
'''

    cases = [
        ("List[Bool]", {"flags": b"false|true\ntrue|false\n", "empty": b"\n\n", "optional": None}),
        ("List[Option[Bool]]", {"optional": b"false|missing|missing|true\ntrue|missing|missing|false\n"}),
    ]
    hives = []
    for index, (typ, outputs) in enumerate(cases):
        source.write_text(program(typ), encoding="utf-8")
        hive = tmp_path / f"flags-{index}.hive"
        bpack_node_only.build(source, hive, edition)
        outputs.update({"hole": None, "accessor": None, "bad": None})
        hives.append((hive, outputs))
        for mode, output in outputs.items():
            got = subprocess.run([sys.executable, "-m", "b_lang.cli", "run", source, "--strict", "--edition", edition],
                                 cwd=project, input=mode.encode(), capture_output=True, timeout=45)
            if output is None:
                assert got.returncode and not got.stdout and b"getter was executed" not in got.stderr, got
            else:
                assert (got.returncode, got.stdout, got.stderr) == (0, output, b""), got

    engine = native.engine()
    shutil.rmtree(project)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for hive, outputs in hives:
        for mode, output in outputs.items():
            got = subprocess.run([engine, "run", hive], env=env, input=mode.encode(),
                                 capture_output=True, timeout=60)
            if output is None:
                assert got.returncode and not got.stdout and b"Expected" in got.stderr, got
                assert b"getter was executed" not in got.stderr
            else:
                assert (got.returncode, got.stdout, got.stderr) == (0, output, b""), got
