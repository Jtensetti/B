import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import editions, native

FIX = Path(__file__).parent / 'native_fixtures'
CLI = [sys.executable, '-m', 'b_lang.cli']


def invoke(args, **kwargs):
    return subprocess.run(list(map(str, args)), text=True, encoding='utf-8', capture_output=True, **kwargs)


def success(result):
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.fixture(scope='module')
def vm():
    if os.environ.get('BVM') or shutil.which('bvm') or shutil.which('go'):
        return native.engine()
    pytest.skip('standalone engine or Go toolchain required')


@pytest.mark.parametrize('edition', editions.catalog())
def test_unchanged_source_from_every_edition(vm, edition):
    run = invoke([*CLI, 'run', FIX / 'early.b', '--edition', edition, '--backend', 'native'], env={**os.environ, 'BVM': vm})
    assert success(run) == '42\n'


@pytest.mark.parametrize(('file', 'expected'), [('v1.bir', '42\n'), ('v2.bir', '2.0\n')])
def test_original_wire_formats_with_no_edition_marker(vm, file, expected):
    assert success(invoke([vm, FIX / file])) == expected


def test_manifest_preserves_the_original_unit_semantics(vm, tmp_path):
    (tmp_path / 'b.toml').write_text('[language]\nedition = "0.20.1"\n')
    project = tmp_path / 'nested'; project.mkdir()
    source = project / 'scale.bee'; shutil.copyfile(FIX / 'scale.bee', source)
    common = {**os.environ, 'BVM': vm}
    built = invoke([*CLI, 'build', source, '--target', 'bir'], env=common)
    assert json.loads(success(built))['language_edition'] == '0.20.1'
    assert success(invoke([*CLI, 'run', source, '--backend', 'native'], env=common)) == '2.0\n'
    assert 'E_UNIT' in invoke([*CLI, 'check', source, '--edition', '0.33']).stderr
    lock = tmp_path / 'edition.lock.json'
    success(invoke([*CLI, 'lock', source, '--out', lock]))
    success(invoke([*CLI, 'check', source, '--strict', '--lock', lock]))
    assert source.read_bytes() == (FIX / 'scale.bee').read_bytes()


def test_oldest_float_guard_reproduces_historical_behavior(vm, tmp_path):
    source = tmp_path / 'value.b'; source.write_text('let x: Float = 1\nprint x\n')
    for edition, expected in [('0.1', '1\n'), ('0.2', '1.0\n')]:
        base = [*CLI, 'run', source, '--edition', edition]
        assert success(invoke(base)) == expected
        assert success(invoke([*base, '--backend', 'native'], env={**os.environ, 'BVM': vm})) == expected


def test_standalone_distribution(vm, tmp_path):
    source = tmp_path / 'program.bee'; shutil.copyfile(FIX / 'program.bee', source)
    binary = tmp_path / ('invoice.exe' if os.name == 'nt' else 'invoice')
    sample = '[{"label":"a","n":4,"note":"yes"},{"label":"b","n":2}]'
    expected = '[6,4,1]\n[8]\nSTRASSE\nος\n'
    assert success(invoke([*CLI, 'run', source], input=sample)) == expected
    success(invoke([*CLI, 'build', source, '--strict', '--target', 'native', '-o', binary], env={**os.environ, 'BVM': vm}))
    source.unlink()
    env = {**os.environ, 'PATH': str(tmp_path / 'no-hosts'), 'BVM': 'missing', 'PYTHONPATH': 'missing'}
    assert success(invoke([binary], input=sample, env=env, cwd=tmp_path)) == expected
    damaged = binary.with_name('damaged-' + binary.name)
    shutil.copy2(binary, damaged)
    data = bytearray(damaged.read_bytes())
    data[-49] ^= 1
    damaged.write_bytes(data)
    # Signed macOS executables may be stopped by the OS before our integrity check.
    assert invoke([damaged], env=env).returncode != 0


def test_wire_features_and_errors(vm, tmp_path):
    original = json.loads((FIX / 'v1.bir').read_text()); path = tmp_path / 'future.bir'
    original.update(language_edition='future-source-with-old-instructions', execution_rules=1)
    path.write_text(json.dumps(original)); assert success(invoke([vm, path])) == '42\n'
    original['statements'].append({'op': 'print', 'expression': {'op': 'future-operation'}})
    path.write_text(json.dumps(original)); result = invoke([vm, path]); assert result.returncode and not result.stdout
    assert 'unknown expression' in result.stderr
    original['statements'].pop(); original['execution_rules'] = 900
    path.write_text(json.dumps(original)); assert 'unsupported execution rules' in invoke([vm, path]).stderr


def test_native_rejection_preserves_existing_output(vm, tmp_path):
    source = tmp_path / 'foreign.bee'; source.write_text('use js:semver as versions\nprint versions.valid("1.0.0")\n')
    output = tmp_path / 'old-app'; output.write_bytes(b'old executable')
    res = invoke([*CLI, 'build', source, '--target', 'native', '-o', output], env={**os.environ, 'BVM': vm})
    assert res.returncode and 'E_FOREIGN' in res.stderr and output.read_bytes() == b'old executable'


def test_contracts_are_enforced_by_the_engine(vm, tmp_path):
    source = tmp_path / 'contract.bee'
    source.write_text('fn positive(x: Int) -> Int pure requires x > 0 = x\nlet n: Int = from_json(stdin_text())\nprint positive(n)\n')
    output = invoke([*CLI, 'run', source, '--backend', 'native'], input='-2', env={**os.environ, 'BVM': vm})
    assert output.returncode and 'Precondition' in output.stderr and output.stdout == ''


def test_builder_recovers_from_an_outdated_system_engine(tmp_path, monkeypatch):
    if not shutil.which('go'):
        pytest.skip('Go is needed to build the matching engine')
    fake = tmp_path / ('bvm.cmd' if os.name == 'nt' else 'bvm')
    fake.write_text('@exit /b 1' if os.name == 'nt' else '#!/bin/sh\nexit 1\n')
    fake.chmod(0o755)
    monkeypatch.delenv('BVM', raising=False)
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('B_CACHE_DIR', str(tmp_path / 'cache'))
    binary = tmp_path / ('answer.exe' if os.name == 'nt' else 'answer')
    success(invoke([*CLI, 'build', FIX / 'early.b', '--target', 'native', '-o', binary]))
    assert success(invoke([binary], env={**os.environ, 'PATH': str(tmp_path)})) == '42\n'


def test_nested_list_order_matches_the_reference_host(vm, tmp_path):
    source = tmp_path / 'lists.bee'
    source.write_text('print [["a"]] < [["b"]]\n'
                      'let xs = [[2], [1, 3], [1], [1, 2]]\n'
                      'print sorted(xs)\nprint min(xs) ?? [0]\nprint max(xs) ?? [0]\n')
    expected = 'True\n[[1], [1, 2], [1, 3], [2]]\n[1]\n[2]\n'
    assert success(invoke([*CLI, 'run', source])) == expected
    assert success(invoke([*CLI, 'run', source, '--backend', 'native'], env={**os.environ, 'BVM': vm})) == expected


def test_new_source_and_artifact_names(vm, tmp_path):
    source = tmp_path / "round.bee"
    manifest = tmp_path / "b.toml"
    manifest.write_text('[language]\nedition = "0.38"\n', encoding="utf-8")
    source.write_text('let readings: List[Int] = [2, 3, 5]\nprint tally(readings)\nprint total(readings)\n',
                      encoding="utf-8")
    cli = [sys.executable, "-m", "b_lang.cli"]

    def run(*args, expected=0, **kwargs):
        result = subprocess.run([*map(str, args)], capture_output=True, text=True, **kwargs)
        assert result.returncode == expected, result.stderr
        return result

    assert run(*cli, "run", source).stdout == "3\n10\n"
    assert run(vm, "run", source).stdout == "3\n10\n"
    assert run(*cli, "run", source, "--backend", "native").stdout == "3\n10\n"
    comb = tmp_path / "round.comb"
    run(*cli, "build", source, "--target", "comb", "-o", comb)
    raw = json.loads(comb.read_bytes())
    assert raw["language_edition"] == "0.38"
    assert raw["schema"] == "bir"
    assert run(vm, comb).stdout == "3\n10\n"
    assert json.loads(run(*cli, "comb", source).stdout)["schema"] == "bir"
    run(vm, "build", source, "--target", "hive")
    package = source.with_suffix(".hive")
    run(vm, "verify", package)
    assert run(vm, "run", package).stdout == "3\n10\n"
    package.unlink()
    run(*cli, "build", source, "--target", "hive")
    assert run(*cli, "run", package).stdout == "3\n10\n"
    run(*cli, "seal", source)
    assert run(*cli, "run", tmp_path / "round.bee.cell.json").stdout == "3\n10\n"
    legacy = tmp_path / "legacy.bee"
    legacy.write_text('print len("bee")\n', encoding="utf-8")
    assert run(*cli, "run", legacy, "--edition", "0.37").stdout == "3\n"
    assert run(vm, "run", legacy, "--edition", "0.37").stdout == "3\n"
    source.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
    assert "renamed to tally" in run(*cli, "run", source, expected=1).stderr
    assert "renamed to tally" in run(vm, "run", source, expected=1).stderr
    assert "E_NAME" in run(*cli, "build", source, "--target", "comb", expected=1).stderr
    assert run(*cli, "run", source, "--edition", "0.37").stdout == "3\n"


def test_public_word_table_is_unambiguous():
    from b_lang.source_words import aliases

    names = aliases()
    assert len(names) == len(set(names.values()))
    assert not (set(names) & set(names.values()))


@pytest.mark.parametrize("program,line,column,callee", [
    ('fn shared(x: Text) -> Int = 0\nprint shared(3)\n', 2, 7, "shared"),
    ('fn shared(x: Text) -> Int = 0\nprint 3 |> shared\n', 2, 12, "shared"),
    ('fn shared(x: Text) -> Int = 0\nprint if true then shared(3) else 0\n', 2, 20, "shared"),
])
def test_native_function_type_error_identifies_call_site(vm, tmp_path, program, line, column, callee):
    file = tmp_path / "example.bee"
    file.write_text(program, encoding="utf-8")
    result = invoke([vm, "check", file, "--edition", "0.38"])
    assert result.returncode == 1
    assert "E_TYPE: expected Text, found Int" in result.stderr
    assert f"argument 1 to {callee} at {file}:{line}:{column}" in result.stderr


def test_native_type_error_uses_original_import_file_and_callee(vm, tmp_path):
    module, app = tmp_path / "module.bee", tmp_path / "app.bee"
    module.write_text('fn shared(x: Text) -> Int = 0\nfn bad() -> Int = shared(3)\n', encoding="utf-8")
    app.write_text('import "module.bee" as m\nprint m.bad()\n', encoding="utf-8")
    result = invoke([vm, "check", app, "--edition", "0.38"])
    assert result.returncode == 1
    assert f"argument 1 to shared at {module}:2:19" in result.stderr


def test_call_sites_do_not_enter_compiled_comb(vm, tmp_path):
    a, b = tmp_path / "a.bee", tmp_path / "different.bee"
    outputs = [tmp_path / "a.comb", tmp_path / "b.comb"]
    body = 'fn shared(x: Int) -> Int = x + 1\nprint shared(3)\n'
    a.write_text(body, encoding="utf-8")
    b.write_text("\n\n" + body, encoding="utf-8")
    for src, out in zip((a, b), outputs):
        success(invoke([vm, "build", src, "--edition", "0.38", "--target", "bir", "-o", out]))
    assert outputs[0].read_bytes() == outputs[1].read_bytes()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux engine image and FIFO")
@pytest.mark.parametrize("output", ["default", "installed-link", "running-link", "pack"])
def test_build_keeps_both_engines_during_atomic_upgrade(tmp_path, vm, output):
    import errno
    import time

    installed = tmp_path / "bvm"
    replacement = tmp_path / "next"
    running = tmp_path / "running-link"
    shutil.copy2(vm, installed)
    shutil.copy2(vm, replacement)
    os.link(installed, running)
    new_inode = replacement.stat()
    old_inode = installed.stat()
    source = tmp_path / ("input.comb" if output == "pack" else "bvm.bee")
    os.mkfifo(source)
    args = ["build", source.name, "--target", "native"]
    if output == "pack":
        args = ["pack", source.name, installed.name]
    elif output != "default":
        args.extend(["-o", output])

    with subprocess.Popen([installed, *args], cwd=tmp_path, stderr=subprocess.PIPE) as child:
        try:
            # Opening the writer proves the old engine has started reading.
            deadline = time.monotonic() + 10
            while True:
                try:
                    writer = os.open(source, os.O_WRONLY | os.O_NONBLOCK)
                    break
                except OSError as exc:
                    if exc.errno != errno.ENXIO or child.poll() is not None or time.monotonic() > deadline:
                        raise
                    time.sleep(0.01)
            with os.fdopen(writer, "wb") as stream:
                os.replace(replacement, installed)
                os.link(installed, tmp_path / "installed-link")
                stream.write((FIX / "v1.bir").read_bytes() if output == "pack" else b"print 1\n")
            _, error = child.communicate(timeout=10)
        finally:
            if child.poll() is None:
                child.kill()
    assert child.returncode == 1 and b"E_OUTPUT" in error, error
    assert os.path.samestat(installed.stat(), new_inode)
    assert os.path.samestat((tmp_path / "installed-link").stat(), new_inode)
    assert os.path.samestat(running.stat(), old_inode)
