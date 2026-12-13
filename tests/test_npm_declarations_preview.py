"""Preview npm signatures, executable exports and relocation without the source tree."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import bpack_node, jsmeta, native
from b_lang.types import BError


def package(project, name, **fields):
    path = project / "node_modules" / name
    path.mkdir(parents=True)
    (path / "package.json").write_text(json.dumps({"name": name, "version": "1.0.0", **fields}), encoding="utf-8")
    return path


def test_preview_only_discovers_top_level_callables_and_supported_promises(tmp_path, monkeypatch):
    declarations = package(tmp_path, "service") / "index.d.ts"
    declarations.write_text("""
        // export function commented(): string;
        declare const example: "export function example(): string;";
        declare namespace helpers {
          export function nested(): string;
        }
        declare function privateFn(): string;
        declare function hidden(): Promise<boolean>;
        export { hidden as published };
        export { privateFn as ignored }
          from "./other";
        export function bound(this: string, value: string): string;
        export function overloaded(s: string): Promise<string>;
        export function overloaded(s: number): Promise<number>;
        export function input(p: Promise<string>): string;
        export function wrapped(): PromiseLike<string>;
        export function nestedPromise(): Array<Promise<string>>;
        export function noValue(): Promise<void>;
        export default function (s: string): Promise<string | undefined>;
        export declare const lookup: (keys: readonly string[], upper?: boolean) => Promise<Record<string, string>>;
        export declare function read(): Promise<Uint8Array>;
        export function readFloats(): Float32Array;
    """, encoding="utf-8")
    monkeypatch.setattr(jsmeta, "ALLOW_PACKAGE_SUBPATHS", True)
    sigs, source = jsmeta.discover_dts("service", tmp_path)
    assert source == str(declarations.resolve())
    assert set(sigs) == {"default", "lookup", "read", "readFloats", "published"}
    assert tuple(map(str, sigs["lookup"].params)) == ("List[Text]", "Bool")
    assert sigs["lookup"].required == 1
    assert str(sigs["lookup"].result) == "Dict[Text, Text]"
    assert str(sigs["default"].result) == "Option[Text]"
    assert str(sigs["read"].result) == "List[Int]"
    assert str(sigs["readFloats"].result) == "List[Float]"


def test_preview_matches_subpaths_before_types_and_respects_blocked_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(jsmeta, "ALLOW_PACKAGE_SUBPATHS", True)
    pkg = package(tmp_path, "@tools/kit", types="root.d.ts", exports={
        ".": "./index.js",
        "./*": {"types": "./*.d.ts", "default": "./*.js"},
        "./text/*": {"import": "./dist/*.mjs"},
        "./text/private": None,
        "./external": {"types": "../outside.d.ts", "default": "./index.js"},
        "./missing": {"types": "./missing.d.ts", "default": "./index.js"},
    })
    (pkg / "dist").mkdir()
    for path in ["root.d.ts", "public.d.ts", "dist/name.d.mts", "index.d.ts", "../outside.d.ts"]:
        (pkg / path).write_text("export function label(): string;", encoding="utf-8")
    for suffix, expected in [("", "root.d.ts"), ("/public", "public.d.ts"), ("/text/name", "dist/name.d.mts")]:
        sigs, source = jsmeta.discover_dts("@tools/kit" + suffix, tmp_path)
        assert set(sigs) == {"label"} and source == str((pkg / expected).resolve())
    for name in ["text/private", "external", "missing", "../outside", "node_modules/other"]:
        assert jsmeta.discover_dts("@tools/kit/" + name, tmp_path) == ({}, None)


def test_preview_does_not_find_types_from_cwd_or_shadowed_install(tmp_path, monkeypatch):
    project = tmp_path / "inner"
    package(project, "service")
    for base in (tmp_path, tmp_path / "cwd"):
        (package(base, "service") / "index.d.ts").write_text("export function shadow(): string;")
    monkeypatch.chdir(tmp_path / "cwd")
    monkeypatch.setattr(jsmeta, "ALLOW_PACKAGE_SUBPATHS", True)
    assert jsmeta.discover_dts("service", project) == ({}, None)


@pytest.fixture()
def cli(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    source = project / "main.bee"
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))

    def command(action, *args, edition="0.39-preview"):
        strict = ["--strict"] if action in ("check", "run", "build") else []
        return subprocess.run([sys.executable, "-m", "b_lang.cli", action, source, "--edition", edition,
                               *strict, *args], cwd=tmp_path, capture_output=True, timeout=120)

    return source, command


def test_preview_static_check_never_loads_npm_and_reports_bad_calls(cli):
    source, command = cli
    pkg = package(source.parent, "lookup")
    (pkg / "index.js").write_text("throw Error('must not initialize during check');")
    (pkg / "index.d.ts").write_text("export function read(key: string): Promise<boolean>;")
    prefix = 'use js:"lookup" as lookup\n'
    source.write_text(prefix + 'print lookup.read("present")\n')
    checked = command("check")
    assert checked.returncode == 0 and b"dts-auto-discovery" in checked.stdout, checked
    assert command("check", edition="0.38").returncode != 0
    source.write_text(prefix + "print lookup.read(true)\n")
    bad = command("check")
    assert bad.returncode and b"Text" in bad.stderr and b"Bool" in bad.stderr, bad


def require_node():
    try:
        bpack_node._node_executable()
    except BError as exc:
        pytest.skip(str(exc))


def test_preview_rejections_and_wrong_resolved_types_are_errors(cli):
    require_node()
    source, command = cli
    pkg = package(source.parent, "lookup")
    (pkg / "index.d.ts").write_text("export function read(key: string): Promise<string>;")
    (pkg / "index.js").write_text("""
        exports.read = async key => {
          if (key === 'reject') throw Error('lookup rejected');
          return 23;
        };
    """)
    for arg, reason in [("reject", b"lookup rejected"), ("wrong-type", b"declared Text")]:
        source.write_text(f'use js:"lookup" as lookup\nprint lookup.read("{arg}")\n')
        ran = command("run")
        assert ran.returncode != 0 and reason in ran.stderr, ran


def test_preview_calls_and_seals_conditional_defaults_promises_and_external_types(tmp_path, cli):
    require_node()
    source, command = cli
    project = source.parent
    kit = package(project, "@demo/kit", types="./root.d.ts", exports={
        ".": "./index.js",
        "./format": {
            "import": {"types": "./import.d.mts", "default": "./import.mjs"},
            "require": {"types": "./require.d.cts", "default": "./require.cjs"},
        },
        "./lookup": {"import": {"types": "./lookup.d.mts", "default": "./lookup.mjs"}},
    })
    (kit / "root.d.ts").write_text("export function invalid(): number;")
    (kit / "import.d.mts").write_text("export function format(value: boolean): boolean;")
    (kit / "import.mjs").write_text("throw Error('wrong condition');")
    (kit / "require.d.cts").write_text("export const format: (value: string) => Promise<string>;")
    (kit / "require.cjs").write_text("exports.format = async value => value.toUpperCase();")
    (kit / "lookup.d.mts").write_text("export default function lookup(key: string): Promise<string | undefined>;")
    (kit / "lookup.mjs").write_text("export default async key => key === 'bee' ? 'honey' : undefined;")
    cjs = package(project, "wrap")
    (cjs / "index.js").write_text("""
        'use strict';
        module.exports = async function (text) {
          if (this !== undefined) throw Error('unexpected receiver');
          return '[' + text + ']';
        };
    """)
    external = package(project, "@types/wrap")
    (external / "index.d.ts").write_text("declare function wrap(text: string): Promise<string>; export = wrap;")
    package(project, "@types/unrelated")
    targets = ["@demo/kit/format", "@demo/kit/lookup", "wrap"]
    assert set(bpack_node._packages(project, targets, allow_subpaths=True)) == {kit, cjs, external}
    source.write_text('''use js:"@demo/kit/format" as fmt
use js:"@demo/kit/lookup" as lookup
use js:"wrap" as wrap
print wrap.default(fmt.format(lookup.default("bee") ?? "missing"))
print lookup.default("other") ?? "missing"
''')
    expected = b"[HONEY]\nmissing\n"
    ran = command("run")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, expected, b""), ran
    cases = project / "cases.json"
    cases.write_text(json.dumps({
        "js:@demo/kit/format.format": [["honey"]],
        "js:@demo/kit/lookup.default": [["bee"], ["other"]],
        "js:wrap.default": [["HONEY"]],
    }))
    locked = command("qualify", "--cases", cases)
    assert locked.returncode == 0 and b"Recorded 3 of 3" in locked.stdout, locked
    verified = command("verify-api", "--require-examples")
    assert verified.returncode == 0, verified
    hive = tmp_path / "app.hive"
    built = command("build", "--target", "hive", "--node-only", "-o", hive)
    assert built.returncode == 0, built
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "fresh-cache")}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    replay = subprocess.run([engine, "run", hive], cwd=tmp_path, env=env, capture_output=True, timeout=60)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, b""), replay
