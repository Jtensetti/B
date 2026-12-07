"""Two real npm libraries, nullable output, and a rejected return boundary."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from compare_node_only import dependency_hashes
from node_only import seal
from paired_launch import isolated_env


ROOT = Path(__file__).resolve().parents[3]
ACCEPT = '''use js:"fastest-levenshtein" as words
use js:semver as versions
let query = "Trellebog"
let suggestion = words.closest(query, ["Malmö", "Trelleborg", "Lund"])
print suggestion
print words.distance(query, suggestion)
print versions.valid("v1.2.3") ?? "invalid"
print versions.valid("not a version") ?? "invalid"
'''
BAD_RETURN = '''use js:semver as versions
foreign versions.coerce(Text) -> Text
print versions.coerce("v1.2")
'''


@pytest.mark.parametrize("route", ["probe", "cli"])
@pytest.mark.parametrize("source,expected", [
    (ACCEPT, ["Trelleborg", "1", "1.2.3", "invalid"]),
    (BAD_RETURN, None),
], ids=["two-packages-and-option", "wrong-foreign-return"])
def test_node_only_matches_hosted_boundary(tmp_path, source, expected, route):
    modules = Path(os.environ.get(
        "BEE_TEST_NODE_MODULES", ROOT / "experiments" / "node-interop" / "node_modules"
    ))
    if not os.environ.get("BVM") or not modules.is_dir():
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM and the pinned npm packages")
        pytest.skip("Node-only probe needs BVM and the pinned npm packages")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    project.mkdir()
    shutil.copytree(modules, project / "node_modules")
    path = project / "app.bee"
    path.write_text(source, encoding="utf-8")
    hosted, node = tmp_path / "hosted.hive", tmp_path / "node.hive"
    cmd = [sys.executable, "-m", "b_lang.cli", "build", path, "--target", "hive"]
    edition = "0.37" if route == "probe" else "0.38"
    subprocess.run([*cmd, "--edition", edition, "--strict", "-o", hosted],
                   check=True, timeout=150)
    if route == "probe":
        seal(path, node)
    else:
        subprocess.run([*cmd, "--node-only", "-o", node], check=True, timeout=150)
    hosted_files, hosted_python = dependency_hashes(hosted)
    node_files, node_python = dependency_hashes(node)
    assert hosted_files == node_files and hosted_python and not node_python
    assert any("/semver/" in key for key in node_files)
    if expected is not None:
        assert any("/fastest-levenshtein/" in key for key in node_files)
    shutil.rmtree(project)

    for archive in (hosted, node):
        env = isolated_env(tmp_path, tmp_path / archive.stem)
        forced_cache = tmp_path / "host-node-cache"
        env["NODE_COMPILE_CACHE"] = str(forced_cache)
        env["NODE_OPTIONS"] = "--require=host-module-that-does-not-exist"
        subprocess.run([engine, "verify", archive], env=env, check=True, timeout=30)
        run = subprocess.run([engine, "run", archive], cwd=tmp_path, env=env,
                             capture_output=True, text=True, timeout=30)
        assert not forced_cache.exists()
        if expected is None:
            assert run.returncode != 0 and not run.stdout
            diagnostic = ("Export did not return the declared Text value" if archive == hosted
                          else "Expected Text at B boundary")
            if archive == node and route == "cli":
                diagnostic = "Expected Text at Bee boundary"
            assert diagnostic in run.stderr, run.stderr
        else:
            assert (run.returncode, run.stdout.splitlines(), run.stderr) == (0, expected, "")


@pytest.mark.parametrize("name,edition,diagnostic", [
    ("b.toml", "0.39-preview", "Project manifests are not supported"),
    ("app.bee.api-lock.json", "0.38", "API locks require edition 0.39-preview"),
    ("app.bee.api-lock.json", "0.39-preview", "E_API_CONTRACT: The API lock is not valid JSON"),
])
def test_rejects_unhandled_project_contracts(tmp_path, name, edition, diagnostic):
    source = tmp_path / "app.bee"
    source.write_text(ACCEPT, encoding="utf-8")
    (tmp_path / name).write_text("", encoding="utf-8")
    output = tmp_path / "app.hive"
    with pytest.raises(ValueError, match="project manifests or checked API locks"):
        seal(source, output)
    assert not output.exists()
    result = subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", source, "--target", "hive",
         "--node-only", "--edition", edition, "-o", output], capture_output=True, text=True, timeout=30,
    )
    assert result.returncode and diagnostic in result.stderr
    assert not output.exists()

@pytest.mark.parametrize("extra, suffix, diagnostic", [
    ([], "print 9007199254740993\n", "Int literal exceeds"),
    (["--edition", "0.39-preview"], "print -9007199254740992\n", "Int literal exceeds"),
    ([], "print to_json([1, 2])\n", "Unsupported expression"),
    ([], "print 1 + 2\n", "Unsupported expression add"),
    (["--storage", "compact"], "print 1 + 2\n", "Unsupported expression add"),
    (["--storage", "compact", "--include-npm", "semver"], "", "without provider, delta or dependency overrides"),
])
def test_cli_rejects_without_replacing_output(tmp_path, extra, suffix, diagnostic):
    source, output = tmp_path / "app.bee", tmp_path / "app.hive"
    source.write_text('use js:semver as versions\n' + suffix, encoding="utf-8")
    output.write_bytes(b"previous")
    result = subprocess.run(
        [sys.executable, "-m", "b_lang.cli", "build", source, "--target", "hive",
         "--node-only", "-o", output, *extra], capture_output=True, text=True, timeout=30,
    )
    assert result.returncode and diagnostic in result.stderr, result.stderr
    assert output.read_bytes() == b"previous"


def test_preview_cli_checks_locked_npm_examples_before_sealing(tmp_path):
    modules = Path(os.environ.get(
        "BEE_TEST_NODE_MODULES", ROOT / "experiments" / "node-interop" / "node_modules"
    ))
    if not os.environ.get("BVM") or not modules.is_dir():
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM and the pinned npm packages")
        pytest.skip("Node-only probe needs BVM and the pinned npm packages")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    project.mkdir()
    shutil.copytree(modules, project / "node_modules")
    path = project / "app.bee"
    path.write_text('use js:semver as versions\n'
                    'print versions.valid("v1.2.3") ?? "invalid"\n', encoding="utf-8")
    inputs = project / "examples.json"
    inputs.write_text('{"js:semver.valid":[["v1.2.3"],["invalid"]]}', encoding="utf-8")
    cli = [sys.executable, "-m", "b_lang.cli"]
    flags = ["--edition", "0.39-preview"]
    qualified = subprocess.run([*cli, "qualify", path, "--cases", inputs, *flags],
                               capture_output=True, text=True, timeout=30)
    assert qualified.returncode == 0, qualified
    lock_path = path.with_suffix(".bee.api-lock.json")
    lock = json.loads(lock_path.read_bytes())
    node = tmp_path / "approved.hive"
    build = [*cli, "build", path, "--target", "hive", "--node-only", *flags, "-o", node]
    accepted = subprocess.run(build, capture_output=True, text=True, timeout=60)
    assert accepted.returncode == 0, accepted
    approved = node.read_bytes()
    lock["operations"]["js:semver.valid"]["calls"][0]["output"] = "9.0.0"
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    denied = subprocess.run(build, capture_output=True, text=True, timeout=60)
    assert denied.returncode and 'E_API_BEHAVIOR: js:semver.valid' in denied.stderr, denied
    assert node.read_bytes() == approved
    shutil.rmtree(project)
    isolated = isolated_env(tmp_path, tmp_path / "npm-cache")
    replay = subprocess.run([engine, "run", node], cwd=tmp_path, env=isolated,
                            capture_output=True, text=True, timeout=30)
    assert replay.returncode == 0 and replay.stdout.splitlines() == ["1.2.3"] and not replay.stderr, replay


def test_preview_node_only_reads_dynamic_npm_input_offline(tmp_path):
    modules = Path(os.environ.get(
        "BEE_TEST_NODE_MODULES", ROOT / "experiments" / "node-interop" / "node_modules"
    ))
    if not os.environ.get("BVM") or not (modules / "fastest-levenshtein").is_dir():
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM and the pinned npm packages")
        pytest.skip("Node-only probe needs BVM and the pinned npm packages")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    project.mkdir()
    shutil.copytree(modules / "fastest-levenshtein", project / "node_modules" / "fastest-levenshtein")
    source = project / "client.bee"
    source.write_text('''use js:"fastest-levenshtein" as words
let query = read_input()
print words.closest(query, ["Trelleborg", "Malmö"])
print query
print read_input()
''', encoding="utf-8")
    archive = tmp_path / "client.hive"
    subprocess.run([sys.executable, "-m", "b_lang.cli", "build", source, "--strict", "--edition",
                    "0.39-preview", "--target", "hive", "--node-only", "-o", archive],
                   check=True, timeout=150)
    _, has_python = dependency_hashes(archive)
    assert not has_python
    shutil.rmtree(project)
    env = isolated_env(tmp_path, tmp_path / "offline-receiver")

    def replay(raw):
        return subprocess.run([engine, "run", archive], input=raw, env=env, cwd=tmp_path,
                              capture_output=True, timeout=30)

    for raw, expected in (
        (b"Trellebog", b"Trelleborg\nTrellebog\n\n"),
        ("\ufeffMalmö\r\n\r".encode("utf-8"), "Malmö\n\ufeffMalmö\n\n\n\n".encode("utf-8")),
        (b"", "Malmö\n\n\n".encode("utf-8")),
    ):
        good = replay(raw)
        assert (good.returncode, good.stdout, good.stderr) == (0, expected, b""), good
    bad = replay(b"\xff")
    assert bad.returncode and not bad.stdout and b"ERR_ENCODING_INVALID_ENCODED_DATA" in bad.stderr, bad


def test_preview_list_result_consumed_and_qualified(tmp_path):
    if not os.environ.get("BVM"):
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM")
        pytest.skip("Node-only probe needs BVM")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    module = project / "node_modules" / "bee-list-fixture"
    module.mkdir(parents=True)
    (module / "package.json").write_text(
        '{"name":"bee-list-fixture","version":"1.0.0","main":"index.cjs","license":"MIT"}')
    (module / "index.cjs").write_text("""
exports.split = async value => {
    if (value === 'mixed') return ['Malmö', 5];
    if (value === 'sparse') return ['Malmö', , 'Å'];
    if (value === 'accessor') {
        const items = ['Malmö', 'Å'];
        Object.defineProperty(items, 1, {get() { throw Error('getter called'); }});
        return items;
    }
    return value ? value.split('|') : [];
};
exports.join = list => list.join(' / ');
""")
    source = project / "app.bee"
    source.write_text('''use js:"bee-list-fixture" as library
foreign library.split(Text) -> List[Text]
foreign library.join(List[Text]) -> Text
let items = library.split(read_input())
print library.join(items)
''', encoding="utf-8")
    inputs = project / "cases.json"
    inputs.write_text(json.dumps({
        "js:bee-list-fixture.split": [["Malmö|Å"], [""]],
        "js:bee-list-fixture.join": [[["Malmö", "Å"]], [[]]],
    }), encoding="utf-8")
    cli = [sys.executable, "-m", "b_lang.cli"]
    flags = ["--edition", "0.39-preview"]
    qualified = subprocess.run([*cli, "qualify", source, "--cases", inputs, *flags],
                               capture_output=True, text=True, timeout=30)
    assert qualified.returncode == 0, qualified
    archive = tmp_path / "app.hive"
    build = [*cli, "build", source, "--target", "hive", "--node-only", "--storage", "compact",
             *flags, "-o", archive]
    accepted = subprocess.run(build, capture_output=True, text=True, timeout=120)
    assert accepted.returncode == 0, accepted
    before = dependency_hashes(archive)
    assert not before[1]
    sealed = archive.read_bytes()
    lock = source.with_suffix(".bee.api-lock.json")
    contract = json.loads(lock.read_text())
    rows = contract["operations"]["js:bee-list-fixture.split"]["calls"]
    longer = next(row for row in rows if row["args"] == ["Malmö|Å"])
    longer["output"] = list(reversed(longer["output"]))
    lock.write_text(json.dumps(contract))
    denied = subprocess.run(build, capture_output=True, text=True, timeout=90)
    assert denied.returncode and "E_API_BEHAVIOR: js:bee-list-fixture.split" in denied.stderr, denied
    assert archive.read_bytes() == sealed
    shutil.rmtree(project)
    env = isolated_env(tmp_path, tmp_path / "node-cache")
    for value, expected in (("Malmö|Å", "Malmö / Å\n"), ("", "\n")):
        result = subprocess.run([engine, "run", archive], input=value, cwd=tmp_path, env=env,
                                capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")
    for value, diagnostic in (("mixed", "Expected Text at Bee boundary"),
                              ("sparse", "Expected a dense List[Text]"),
                              ("accessor", "Expected List[Text] data values")):
        result = subprocess.run([engine, "run", archive], input=value, cwd=tmp_path, env=env,
                                capture_output=True, text=True, timeout=30)
        assert result.returncode and not result.stdout and diagnostic in result.stderr, result
        assert "getter called" not in result.stderr


def test_preview_numeric_npm_lists_keep_exact_values_and_lock_order(tmp_path):
    if not os.environ.get("BVM"):
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM")
        pytest.skip("Node-only probe needs BVM")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    module = project / "node_modules" / "bee-numeric-list"
    module.mkdir(parents=True)
    (module / "package.json").write_text(
        '{"name":"bee-numeric-list","version":"1.0.0","main":"index.cjs","license":"MIT"}')
    (module / "index.cjs").write_text("""
exports.numbers = async value => {
    if (value === 'mixed') return [0, '2'];
    if (value === 'fraction') return [0, 0.5];
    if (value === 'unsafe') return [0, Number.MAX_SAFE_INTEGER + 1];
    if (value === 'sparse') return [1, , 2];
    if (value === 'accessor') {
        const items = [1, 2];
        Object.defineProperty(items, 1, {get() { throw Error('getter called'); }});
        return items;
    }
    return value ? [-0, -7, Number.MAX_SAFE_INTEGER] : [];
};
exports.touch = list => { if (list.length) list[0] = 100; return list.length; };
exports.label = list => list.map(n => Object.is(n, -0) ? '-0' : String(n)).join('|');
""")
    source = project / "app.bee"
    source.write_text('''use js:"bee-numeric-list" as library
foreign library.numbers(Text) -> List[Int]
foreign library.touch(List[Int]) -> Int
foreign library.label(List[Int]) -> Text
let items = library.numbers(read_input())
let size = library.touch(items)
print library.label(items)
print library.label([-9007199254740991, -0, -7])
''', encoding="utf-8")
    inputs = project / "cases.json"
    cases = {"js:bee-numeric-list.numbers": [["valid"], [""]],
             "js:bee-numeric-list.touch": [[[0, -7, 9007199254740991]], [[]]],
             "js:bee-numeric-list.label": [[[0, -7, 9007199254740991]], [[]], [[-9007199254740991, 0, -7]]]}
    inputs.write_text(json.dumps(cases), encoding="utf-8")
    cli = [sys.executable, "-m", "b_lang.cli"]
    flags = ["--edition", "0.39-preview"]
    qualified = subprocess.run([*cli, "qualify", source, "--cases", inputs, *flags],
                               capture_output=True, text=True, timeout=30)
    assert qualified.returncode == 0, qualified
    archive = tmp_path / "app.hive"
    build = [*cli, "build", source, "--target", "hive", "--node-only", "--storage", "compact",
             *flags, "-o", archive]
    accepted = subprocess.run(build, capture_output=True, text=True, timeout=120)
    assert accepted.returncode == 0, accepted
    assert not dependency_hashes(archive)[1]
    sealed = archive.read_bytes()
    lock = source.with_suffix(".bee.api-lock.json")
    contract = json.loads(lock.read_text(encoding="utf-8"))
    rows = contract["operations"]["js:bee-numeric-list.numbers"]["calls"]
    longer = next(row for row in rows if row["args"] == ["valid"])
    longer["output"] = list(reversed(longer["output"]))
    lock.write_text(json.dumps(contract), encoding="utf-8")
    denied = subprocess.run(build, capture_output=True, text=True, timeout=90)
    assert denied.returncode and "E_API_BEHAVIOR: js:bee-numeric-list.numbers" in denied.stderr, denied
    assert archive.read_bytes() == sealed
    shutil.rmtree(project)
    env = isolated_env(tmp_path, tmp_path / "node-cache")
    for value, expected in (("valid", "0|-7|9007199254740991\n"), ("", "\n")):
        expected += "-9007199254740991|0|-7\n"
        result = subprocess.run([engine, "run", archive], input=value, cwd=tmp_path, env=env,
                                capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
    for value, diagnostic in (("mixed", "Expected Int at Bee boundary"),
                              ("fraction", "Expected Int at Bee boundary"),
                              ("unsafe", "Expected Int at Bee boundary"),
                              ("sparse", "Expected a dense List[Int]"),
                              ("accessor", "Expected List[Int] data values")):
        result = subprocess.run([engine, "run", archive], input=value, cwd=tmp_path, env=env,
                                capture_output=True, text=True, timeout=30)
        assert result.returncode and not result.stdout and diagnostic in result.stderr, result
        assert "getter called" not in result.stderr


def test_preview_npm_optional_int_lists_keep_null_zero_and_order(tmp_path):
    if not os.environ.get("BVM"):
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM")
        pytest.skip("Node-only probe needs BVM")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    module = project / "node_modules" / "bee-optional-list"
    module.mkdir(parents=True)
    (module / "package.json").write_text(
        '{"name":"bee-optional-list","version":"1.0.0","main":"index.cjs","license":"MIT"}')
    (module / "index.cjs").write_text("""
exports.cells = async mode => {
    if (mode === 'hole') return [0, , -7];
    if (mode === 'unsafe') return [null, Number.MAX_SAFE_INTEGER + 1];
    if (mode === 'false') return [null, false];
    if (mode === 'fraction') return [null, 0.5];
    if (mode === 'missing-list') return null;
    if (mode === 'getter') {
        const a = [0, null];
        Object.defineProperty(a, 1, {get() { throw Error('getter called'); }});
        return a;
    }
    return mode ? [undefined, -0, -7, null, Number.MAX_SAFE_INTEGER] : [];
};
exports.touch = list => { if (list.length) list[0] = 100; return list.length; };
exports.label = list => list.map(n => Object.is(n, -0) ? '-0' : String(n)).join('|');
""")
    source = project / "app.bee"
    source.write_text('''use js:"bee-optional-list" as library
foreign library.cells(Text) -> List[Option[Int]]
foreign library.touch(List[Option[Int]]) -> Int
foreign library.label(List[Option[Int]]) -> Text
let items = library.cells(read_input())
let size = library.touch(items)
print library.label(items)
let literals: List[Option[Int]] = [0, none, -7]
print library.label(literals)
''', encoding="utf-8")
    inputs = project / "cases.json"
    values = [None, 0, -7, None, 9007199254740991]
    cases = {"js:bee-optional-list.cells": [["valid"], [""]],
             "js:bee-optional-list.touch": [[values], [[]]],
             "js:bee-optional-list.label": [[values], [[]], [[0, None, -7]]]}
    inputs.write_text(json.dumps(cases), encoding="utf-8")
    cli = [sys.executable, "-m", "b_lang.cli"]
    flags = ["--edition", "0.39-preview"]
    qualified = subprocess.run([*cli, "qualify", source, "--cases", inputs, *flags],
                               capture_output=True, text=True, timeout=30)
    assert qualified.returncode == 0, qualified
    archive = tmp_path / "app.hive"
    build = [*cli, "build", source, "--target", "hive", "--node-only", "--storage", "compact",
             *flags, "-o", archive]
    accepted = subprocess.run(build, capture_output=True, text=True, timeout=120)
    assert accepted.returncode == 0, accepted
    assert not dependency_hashes(archive)[1]
    before = archive.read_bytes()
    lock = source.with_suffix(".bee.api-lock.json")
    contract = json.loads(lock.read_text(encoding="utf-8"))
    row = next(x for x in contract["operations"]["js:bee-optional-list.cells"]["calls"] if x["args"] == ["valid"])
    row["output"] = [0, None, -7, None, 9007199254740991]
    lock.write_text(json.dumps(contract), encoding="utf-8")
    denied = subprocess.run(build, capture_output=True, text=True, timeout=90)
    assert denied.returncode and "E_API_BEHAVIOR: js:bee-optional-list.cells" in denied.stderr, denied
    assert archive.read_bytes() == before
    shutil.rmtree(project)
    env = isolated_env(tmp_path, tmp_path / "node-cache")
    cmd = [engine, "run", archive]
    for payload, expected in (("valid", "null|0|-7|null|9007199254740991"), ("", "")):
        actual = subprocess.run(cmd, input=payload, cwd=tmp_path, env=env, capture_output=True,
                                text=True, timeout=30)
        assert (actual.returncode, actual.stdout, actual.stderr) == (0, expected + "\n0|null|-7\n", ""), actual
    for payload, diagnostic in (
        ("hole", "Expected a dense List[Option[Int]]"), ("missing-list", "Expected List[Option[Int]]"),
        ("unsafe", "Expected Int at Bee boundary"), ("false", "Expected Int at Bee boundary"),
        ("fraction", "Expected Int at Bee boundary"), ("getter", "Expected List[Option[Int]] data values"),
    ):
        rejected = subprocess.run(cmd, input=payload, cwd=tmp_path, env=env, capture_output=True,
                                  text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected
        assert "getter called" not in rejected.stderr


def test_preview_npm_optional_text_lists_keep_empty_and_absent_distinct(tmp_path):
    if not os.environ.get("BVM"):
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Node-only probe needs BVM")
        pytest.skip("Node-only probe needs BVM")
    engine = Path(os.environ["BVM"]).resolve(strict=True)
    project = tmp_path / "source"
    module = project / "node_modules" / "bee-optional-text"
    module.mkdir(parents=True)
    (module / "package.json").write_text(
        '{"name":"bee-optional-text","version":"1.0.0","main":"index.cjs","license":"MIT"}')
    (module / "index.cjs").write_text("""
exports.cells = async mode => {
    if (mode === 'hole') return ['Malmö', , 'Å'];
    if (mode === 'number') return [null, 17];
    if (mode === 'absent-list') return null;
    if (mode === 'getter') {
        const a = ['x'];
        Object.defineProperty(a, 0, {get() { throw Error('getter called'); }});
        return a;
    }
    return mode ? [undefined, '', 'Å 🍯', null] : [];
};
exports.touch = list => { if (list.length) list[0] = 'oops'; return list.length; };
exports.label = list => JSON.stringify(list);
""", encoding="utf-8")
    source = project / "app.bee"
    source.write_text('''use js:"bee-optional-text" as library
foreign library.cells(Text) -> List[Option[Text]]
foreign library.touch(List[Option[Text]]) -> Int
foreign library.label(List[Option[Text]]) -> Text
let cells = library.cells(read_input())
let size = library.touch(cells)
print library.label(cells)
let literals: List[Option[Text]] = ["", none, "Malmö"]
print library.label(literals)
''', encoding="utf-8")
    cli = [sys.executable, "-m", "b_lang.cli"]
    archive = tmp_path / "app.hive"
    accepted = subprocess.run(
        [*cli, "build", source, "--target", "hive", "--node-only", "--storage", "compact",
         "--edition", "0.39-preview", "-o", archive],
        capture_output=True, text=True, timeout=120,
    )
    assert accepted.returncode == 0, accepted
    assert not dependency_hashes(archive)[1]
    shutil.rmtree(project)
    env = isolated_env(tmp_path, tmp_path / "node-cache")
    cmd = [engine, "run", archive]
    for payload, expected in (("normal", '[null,"","Å 🍯",null]'), ("", "[]")):
        actual = subprocess.run(cmd, input=payload, cwd=tmp_path, env=env,
                                capture_output=True, text=True, timeout=30)
        assert (actual.returncode, actual.stdout, actual.stderr) == (
            0, expected + '\n["",null,"Malmö"]\n', ""), actual
    for payload, diagnostic in (
        ("hole", "Expected a dense List[Option[Text]]"),
        ("number", "Expected Text at Bee boundary"),
        ("absent-list", "Expected List[Option[Text]]"),
        ("getter", "Expected List[Option[Text]] data values"),
    ):
        rejected = subprocess.run(cmd, input=payload, cwd=tmp_path, env=env, capture_output=True,
                                  text=True, timeout=30)
        assert rejected.returncode and not rejected.stdout and diagnostic in rejected.stderr, rejected
        assert "getter called" not in rejected.stderr
