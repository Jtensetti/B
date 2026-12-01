import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from b_lang import native

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/native_fixtures/editions"
CLI = [sys.executable, "-m", "b_lang.cli"]
EXE = ".exe" if os.name == "nt" else ""


def invoke(*args, text="", env=None, ok=True):
    result = subprocess.run(list(map(str, args)), input=text, text=True, capture_output=True, env=env)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr, args)
    return result.stdout if ok else result.stderr


@pytest.fixture(scope="module")
def engine():
    if not (os.environ.get("BVM") or shutil.which("bvm") or shutil.which("go")):
        pytest.skip("B engine or Go required")
    return native.engine()


def project(tmp, engine):
    lib = tmp / "tariffs.bir"
    invoke(engine, "build", FIX / "library.bee", "--edition", "0.33", "--target", "bir", "-o", lib)
    app = tmp / "invoice.bee"
    shutil.copyfile(FIX / "client.bee", app)
    cases = {"rates.tariff": [{"args": [0], "output": 0}, {"args": [4], "output": 8}]}
    (tmp / "rates.json").write_text(json.dumps(cases))
    (tmp / "b.toml").write_text('[language]\nedition = "0.20.1"\n'
                                '[libraries]\nrates = "tariffs.bir"\n'
                                '[bindings]\nprice = "rates.tariff"\n'
                                '[compatibility]\nexamples = "rates.json"\n')
    return app, lib, {**os.environ, "BVM": engine}


def test_independent_source_with_data(engine, tmp_path):
    env = {**os.environ, "PATH": str(tmp_path / "empty"), "PYTHONPATH": str(tmp_path / "absent")}
    src = ROOT / "tests/native_fixtures/program.bee"
    out = tmp_path / ("app" + EXE)
    invoke(engine, "build", src, "-o", out, env=env)
    data = '[{"label":"one","n":12,"note":"x"},{"label":"two","n":3}]'
    assert invoke(out, text=data, env=env) == "[15,12,1]\n[24]\nSTRASSE\nος\n"


def test_old_client_new_module_and_atomic_failure(engine, tmp_path):
    app, lib, env = project(tmp_path, engine)
    original = app.read_bytes()
    expected = "8\n40\n"
    out = tmp_path / ("old" + EXE)
    for tool in ([engine], CLI):
        invoke(*tool, "build", app, "--target", "native", "-o", out, env=env)
        assert invoke(out, text="abcd", env={**env, "PATH": ""}) == expected
        assert invoke(*tool, "run", app, text="abcd", env=env) == expected
    old_binary = out.read_bytes()
    independent = tmp_path / "provider"
    independent.mkdir()
    (independent / "b.toml").write_text('[language]\nedition = "0.33"')
    candidate = independent / "candidate.bee"
    candidate.write_text('fn tariff(n: Int) -> Int pure = n * 3\n')
    invoke(engine, "build", candidate, "--target", "bir", "-o", lib)
    assert "E_API_BEHAVIOR" in invoke(*CLI, "build", app, "--target", "native", "-o", out, env=env, ok=False)
    assert out.read_bytes() == old_binary and invoke(out, text="bees") == expected
    candidate.write_text('fn tariff(s: Text) -> Int pure = len(s)\n')
    invoke(engine, "build", candidate, "--target", "bir", "-o", lib)
    assert "E_API_SIGNATURE" in invoke(engine, "build", app, "-o", out, ok=False)
    assert out.read_bytes() == old_binary and app.read_bytes() == original


def test_preserve_compiled_consumer_when_relinking_without_source(engine, tmp_path):
    caller, provider = tmp_path / "application", tmp_path / "provider"
    caller.mkdir()
    provider.mkdir()
    source, library, _ = project(caller, engine)
    provider_source = provider / "rates.bee"
    provider_source.write_text("fn tariff(n: Int) -> Int pure = n + n")
    # First build the project against an older release of the provider.
    invoke(engine, "build", provider_source, "--edition", "0.20.1", "--target", "bir", "-o", library)
    archive = tmp_path / "invoice.bir"
    invoke(engine, "build", source, "--target", "bir", "-o", archive)
    shutil.rmtree(caller)
    newer = provider / "new.bir"
    assert "unavailable" in invoke(engine, "check", FIX / "library.bee", "--edition", "0.20.1", ok=False)
    invoke(engine, "build", FIX / "library.bee", "--edition", "0.33", "--target", "bir", "-o", newer)
    exe = tmp_path / ("upgraded" + EXE)
    cmd = [engine, "build", archive, "--library", f"rates={newer}", "-o", exe]
    invoke(*cmd)
    assert invoke(exe, text="nest") == "8\n40\n"
    provider_source.write_text("fn tariff(n: Int) -> Int pure = n * 3")
    invoke(engine, "build", provider_source, "--target", "bir", "-o", newer)
    assert "E_API_BEHAVIOR" in invoke(*cmd, ok=False)
    assert invoke(exe, text="nest") == "8\n40\n"


def test_first_edition_can_link_checked_library(engine, tmp_path):
    source = tmp_path / "first.b"
    source.write_text("fn price(n: Int) -> Int = n\nprint price(4)")
    assert invoke(engine, "run", source, "--edition", "0.1") == "4\n"
    lib = tmp_path / "rates.bir"
    invoke(engine, "build", FIX / "library.bee", "--target", "bir", "-o", lib)
    (tmp_path / "b.toml").write_text('[language]\nedition = "0.1.0"\n'
                                      '[libraries]\nrates = "rates.bir"\n[bindings]\nprice = "rates.tariff"')
    env = {**os.environ, "BVM": engine}
    for cmd in ([engine], CLI):
        out = tmp_path / ("first-app" + EXE)
        invoke(*cmd, "build", source, "--target", "native", "-o", out, env=env)
        assert invoke(out, env={**env, "PATH": ""}) == "8\n"
        assert invoke(*cmd, "run", source, env=env) == "8\n"


def test_native_checks_pure_examples_and_precedents(engine, tmp_path):
    source = tmp_path / "case.bee"
    source.write_text('fn f(n: Int) -> Int pure = n * 2\nexample f(4) == 9')
    assert "E_EXAMPLE" in invoke(engine, "check", source, ok=False)
    prefix = 'fn gate(id: Text) -> Bool pure = id == "a"\n'
    change = 'also gate("b") like ("a")'
    source.write_text(prefix + 'fn cost(id: Text) -> Int pure = if gate(id) then 0 else 1\n' + change)
    invoke(engine, "check", source)
    source.write_text(prefix + 'fn cost(id: Text) -> Int pure = if id == "a" then 0 else 1\n' + change)
    assert "E_LIKE" in invoke(engine, "check", source, ok=False)


def test_bare_currency_annotation_matches_the_frozen_module_abi(engine, tmp_path):
    source = tmp_path / "fees.bee"
    text = ("currency EUR, SEK\n"
            "fn fee(x: EUR, active: Bool) -> EUR = if active then x * 2.0 else 0.0 as EUR\n"
            "print scalar(fee(1.5 as EUR, true))\n")
    source.write_text(text, encoding="utf-8")
    for tool in ([engine], CLI):
        built = invoke(*tool, "build", source, "--edition", "0.37", "--target", "bir", env={**os.environ, "BVM": engine})
        fee = next(s for s in json.loads(built)["statements"] if s.get("name") == "fee")
        assert fee["type"] == fee["parameters"][0]["type"] == "Float[EUR]"
    assert invoke(engine, "run", source, "--edition", "0.37") == "3.0\n"
    source.write_text(text.replace("else 0.0 as EUR", "else 0.0 as SEK"), encoding="utf-8")
    for tool in ([engine], CLI):
        invoke(*tool, "check", source, "--edition", "0.37", env={**os.environ, "BVM": engine}, ok=False)


def test_builtin_tags_and_physical_conversions_in_the_same_edition(engine, tmp_path):
    source = tmp_path / "units.bee"
    source.write_text("fn width(x: px) -> px = x\n"
                      "fn chars(x: codepoints) -> codepoints = x\n"
                      "print scalar(width(2.0 as px))\nprint scalar(chars(3.0 as codepoints))\n"
                      "print scalar(4.0 as ms)\nprint (1 s) as ms\n", encoding="utf-8")
    for tool in ([engine], CLI):
        assert invoke(*tool, "run", source, "--edition", "0.37") == "2.0\n3.0\n4.0\n1000.0\n"


def test_quantity_crosses_checked_abi(engine, tmp_path):
    # Length and Duration have identical wire representations at runtime.
    client = tmp_path / "client.bee"
    client.write_text("fn trip(x: Length) -> Length pure = x\nprint trip(4 m) as m")
    vendor = tmp_path / "vendor"
    vendor.mkdir()
    (vendor / "b.toml").write_text('[language]\nedition = "0.33"')
    src = vendor / "trip.bee"
    out = tmp_path / "vendor.bir"
    (tmp_path / "b.toml").write_text('[libraries]\nnew = "vendor.bir"\n[bindings]\ntrip = "new.trip"')
    env = {**os.environ, "BVM": engine}
    for signature, accepted in (("Length", True), ("Duration", False)):
        src.write_text(f"fn trip(x: {signature}) -> {signature} pure = x")
        for producer, consumer in (([engine], CLI), (CLI, [engine])):
            invoke(*producer, "build", src, "--target", "bir", "-o", out, env=env)
            reply = invoke(*consumer, "run", client, env=env, ok=accepted)
            assert ("4.0" if accepted else "E_API_SIGNATURE") in reply


def test_hosted_large_library_and_new_b_library(engine, tmp_path):
    pytest.importorskip("numpy")
    app, _, env = project(tmp_path, engine)
    app.write_text('use py:numpy as np\nfn price(n: Int) -> Int pure = n + n\n'
                   'print np.sum(np.arange(1000000))\nprint price(4)\n')
    assert invoke(*CLI, "run", app, env=env).splitlines() == ["499999500000", "8"]


def test_qualify_checks_only_dependencies(tmp_path):
    app = tmp_path / "area.bee"
    app.write_text('use py:math as m\nprint m.sqrt(4.0)\nprint stdin_text()\n')
    cases = tmp_path / "inputs.json"
    cases.write_text('{"py:math.sqrt": [[0.0], [4.0]]}')
    assert "Recorded" in invoke(*CLI, "qualify", app, "--cases", cases, text="entry ran")
    lock = app.with_suffix(".bee.api-lock.json")
    record = json.loads(lock.read_text())
    assert record["operations"]["py:math.sqrt"]["calls"][1] == {"args": [4.0], "output": 2.0}
    assert invoke(*CLI, "verify-api", app, text="entry ran") == "Dependency calls verified\n"
    record["operations"]["py:math.sqrt"]["calls"][1]["output"] = 3.0
    lock.write_text(json.dumps(record))
    assert "E_API_BEHAVIOR" in invoke(*CLI, "run", app, ok=False)


def test_large_b_library_keeps_private_records_and_helpers(engine, tmp_path):
    library = tmp_path / "library.bee"
    library.write_text("record Row {count: Int}\n"
                       "fn row(n: Int) -> Row pure = {count = n}\n" +
                       "".join(f"fn helper{i}(x: Int) -> Int pure = x + {i}\n" for i in range(1500)))
    bir = tmp_path / "library.bir"
    invoke(engine, "build", library, "--target", "bir", "-o", bir)
    app = tmp_path / "app.bee"
    app.write_text('record Row {label: Text}\nprint data.row(42).count\n')
    out = tmp_path / "app.bir"
    invoke(engine, "build", app, "--library", f"data={bir}", "--target", "bir", "-o", out)
    assert invoke(engine, "run", out) == "42\n"
    package = json.loads(out.read_text())
    assert set(package["links"]) == {"data.row"}
    assert len(package["modules"]["data"]["statements"]) >= 1501


def test_frozen_core_words_and_physical_rules(engine, tmp_path):
    src = tmp_path / "physics.bee"
    src.write_text("print len([1,2])")
    assert "unavailable" in invoke(engine, "check", src, "--edition", "0.1", ok=False)
    assert invoke(engine, "run", src, "--edition", "0.25.0") == "2\n"
    src.write_text('fn exchange(n: Money[USD], r: Rate[SEK, USD]) -> Money[SEK] pure = n * r\n'
                   'print exchange(10 USD, 9 SEK per USD) as SEK\n'
                   'print (-5 degC) as K\nprint (0.1 m + 0.2 m) as m\n')
    assert invoke(engine, "run", src) == invoke(*CLI, "run", src) == "90.0\n268.15\n0.3\n"


@pytest.mark.parametrize("edition", ["0.25", "0.33-claude", "0.33"])
def test_numeric_joins_match_each_published_reader(engine, tmp_path, edition):
    src = tmp_path / "joins.bee"
    src.write_text('print [1, 2.5]\nprint {"a": 1, "b": 2.5}\n'
                   'print (if true then 1 else none) ?? 2.5\n'
                   'print if true then [[1]] else [[2.5]]\n')
    expected = invoke(*CLI, "run", src, "--edition", edition)
    assert invoke(engine, "run", src, "--edition", edition) == expected
    if edition == "0.33":
        assert expected == "[1.0, 2.5]\n{'a': 1.0, 'b': 2.5}\n1.0\n[[1.0]]\n"


@pytest.mark.parametrize(("edition", "expected"), [
    ("0.32", "0.30000000000000004"), ("0.33", "0.30000000000000004"), ("0.37", "0.3"),
])
def test_runtime_money_keeps_the_published_arithmetic(engine, tmp_path, edition, expected):
    source = tmp_path / "fee.bee"
    source.write_text("fn add_fee(x: Money[SEK], y: Money[SEK]) -> Money[SEK] pure = x + y\n"
                      "print add_fee(0.1 SEK, 0.2 SEK) as SEK\n")
    artifact = tmp_path / "fee.bir"
    for compiler in ([engine], CLI):
        invoke(*compiler, "build", source, "--edition", edition, "--target", "bir", "-o", artifact)
        assert json.loads(artifact.read_bytes())["language_edition"] == edition
        assert invoke(engine, artifact, env={**os.environ, "PATH": ""}) == expected + "\n"
