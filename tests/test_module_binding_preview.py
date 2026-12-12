"""Module aliases stay local to the file, and local values take precedence in Preview."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


MODEL = """\
let cents: Int = 500
record Invoice { cents: Int }
fn charge(i: Invoice) -> Int = i.cents
fn identity(m: Int) -> Int = m
enum Receipt { Paid(Int), Empty }
"""
APP = """\
import "./model.bee" as m
enum Response { Ok(m.Invoice), No }
fn balance(amount: Int) -> Int = (let m: m.Invoice = m.Invoice(amount) in m.cents)
print balance(5)
print match Response.Ok(m.Invoice(7)) { Response.Ok(m) => m.cents, Response.No => 0 }
print m.charge(m.Invoice(13))
print m.identity(19)
print m.cents
"""
EXPECTED = "5\n7\n13\n19\n500\n"


def test_preview_module_value_scope_survives_both_builds(tmp_path, frontends):
    model, source = tmp_path / "model.bee", tmp_path / "app.bee"
    model.write_text(MODEL)
    source.write_text(APP)
    engine = frontends[1]
    sealed = []
    for i, (cli, edition, expected) in enumerate((
        (engine, "0.38", "500\n500\n13\n19\n500\n"),
        (engine, PREVIEW, EXPECTED),
        (frontends[0], PREVIEW, EXPECTED),
    )):
        observed = invoke(cli, source, "run", edition)
        assert (observed.returncode, observed.stdout, observed.stderr) == (0, expected, ""), observed
        archive = tmp_path / f"invoice-{i}.hive"
        built = invoke(cli, source, "build", edition, "--target", "hive", "-o", archive)
        assert not built.returncode, built
        sealed.append((archive, hashlib.sha256(archive.read_bytes()).hexdigest(), expected))
    source.unlink()
    model.unlink()
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive, pin, expected in sealed:
        result = subprocess.run([*engine, "run", "--expect-sha256", pin, archive], text=True,
                                capture_output=True, timeout=30, cwd=tmp_path, env=env)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


@pytest.mark.parametrize(("target", "runtime"), [("js", "node"), ("py", sys.executable)])
def test_preview_module_value_scope_exports(tmp_path, frontends, target, runtime):
    if not shutil.which(runtime):
        pytest.skip(f"requires {runtime}")
    source, output = tmp_path / "app.bee", tmp_path / f"invoice.{target}"
    (tmp_path / "model.bee").write_text(MODEL)
    source.write_text(APP)
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", target, "-o", output)
    assert not built.returncode, built
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    result = subprocess.run([runtime, output], text=True, capture_output=True, timeout=30, env=env)
    assert (result.returncode, result.stdout, result.stderr) == (0, EXPECTED, ""), result


@pytest.mark.parametrize(("code", "diagnostic"), [
    ('print (let m = "bad" in m.cents)', "E_TYPE"),
    ('print (let m = "bad" in m.charge(m.Invoice(1)))', "E_TYPE"),
    ('print (let m = "bad" in m.Receipt.Paid(3))', "E_TYPE"),
    ('print (let m = "bad" in m.Receipt.Empty)', "E_TYPE"),
    ('print m.charge(m.Invoice("bad"))', "E_TYPE"),
    ("let m = 1", "E_NAME"),
    ("fn f(m: Int) -> Int = m", "E_NAME"),
    ("print [m.cents for m in [m.Invoice(1)]]", "E_NAME"),
    ("print summarize m in [1] { total: sum m }", "E_NAME"),
    ("print count adjacent m, now in [1] where m < now", "E_NAME"),
])
def test_preview_module_rejection_preserves_previous_hive(tmp_path, frontends, code, diagnostic):
    source, archive = tmp_path / "app.bee", tmp_path / "approved.hive"
    (tmp_path / "model.bee").write_text(MODEL)
    source.write_text('import "./model.bee" as m\n' + code + "\n")
    archive.write_bytes(b"previous")
    for cli in frontends:
        rejected = invoke(cli, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert rejected.returncode and diagnostic in rejected.stderr, rejected
        assert archive.read_bytes() == b"previous"


def test_preview_imports_are_checked_before_the_client(tmp_path, frontends):
    # The import may follow its use. A same-named extensionless file is not
    # the module, and a module's own example program must not consume stdin.
    (tmp_path / "rates").write_text("fn charge(n: Int) -> Int = 0\n")
    (tmp_path / "rates.bee").write_text(
        'let result: Text = "global"\n'
        'fn charge(n: Int) -> Int ensures result > 0 = n + 4\n'
        'print 99\nassert read_input() == "demo"\n'
    )
    source = tmp_path / "invoice.bee"
    source.write_text('print rates.charge(7)\nimport "./rates" as rates\n')
    for cli in frontends:
        run = subprocess.run([*cli, "run", source, "--edition", PREVIEW], input="client", text=True,
                             capture_output=True, timeout=30)
        assert (run.returncode, run.stdout, run.stderr) == (0, "11\n", ""), run


@pytest.mark.parametrize(("broken", "diagnostic"), [
    ("fn rate() -> Int = cents", "E_NAME"),
    ("fn rate() -> Int = price()", "E_NAME"),
    ("fn rate() -> Int = 1\nprint missing", "E_NAME"),
    ("fn rate() -> Int = 1\nassert false", "E_ASSERT"),
])
def test_preview_import_checks_do_not_capture_client_values(tmp_path, frontends, broken, diagnostic):
    (tmp_path / "rates.bee").write_text(broken + "\n")
    source = tmp_path / "invoice.bee"
    source.write_text('let cents = 3\nfn price() -> Int = 5\nimport "./rates.bee" as rates\nprint rates.rate()\n')
    for cli in frontends:
        checked = invoke(cli, source, "check")
        assert checked.returncode and diagnostic in checked.stderr, checked
