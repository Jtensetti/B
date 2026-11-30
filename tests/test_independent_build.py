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


def invoke(*args, text="", env=None, ok=True):
    r = subprocess.run([str(a) for a in args], input=text, text=True, capture_output=True, env=env)
    assert (r.returncode == 0) == ok, (r.stdout, r.stderr, args)
    return r.stdout if ok else r.stderr


@pytest.fixture(scope="module")
def engine():
    if not (os.environ.get("BVM") or shutil.which("bvm") or shutil.which("go")):
        pytest.skip("B engine or Go required")
    return native.engine()


def project(tmp, engine):
    lib = tmp / "tariffs.bir"
    env = {**os.environ, "BVM": engine}
    invoke(engine, "build", FIX/"library.bee", "--edition", "0.33", "--target", "bir", "-o", lib)
    app = tmp / "invoice.bee"
    shutil.copyfile(FIX/"client.bee", app)
    (tmp/"rates.json").write_text(json.dumps({"rates.tariff": [{"args":[0],"output":0},{"args":[4],"output":8}]}))
    manifest = '[language]\nedition="0.20.1"\n[libraries]\nrates="tariffs.bir"\n[bindings]\nprice="rates.tariff"\n[compatibility]\nexamples="rates.json"\n'
    (tmp/"b.toml").write_text(manifest)
    return app,lib,env


def test_independent_source_with_data(engine, tmp_path):
    env = {**os.environ, "PATH": str(tmp_path / "empty"), "PYTHONPATH": str(tmp_path/"absent")}
    src = ROOT/"tests/native_fixtures/program.bee"
    path = tmp_path/("invoice.exe" if os.name=="nt" else "invoice")
    invoke(engine, "build", src, "-o", path, env=env)
    data = '[{"label":"one","n":12,"note":"x"},{"label":"two","n":3}]'
    assert invoke(path, text=data, env=env) == "[15,12,1]\n[24]\nSTRASSE\nος\n"


def test_old_client_new_module_and_atomic_failure(engine,tmp_path):
    app,lib,env = project(tmp_path,engine)
    original = app.read_bytes()
    expected="8\n40\n"
    for tool in ([engine],CLI):
        path=tmp_path/("old.exe" if os.name=="nt" else "old")
        invoke(*tool, "build", app, "--target","native","-o",path,env=env)
        assert invoke(path,text="abcd",env={**env,"PATH":""}) == expected
        assert invoke(*tool,"run",app,text="abcd",env=env)==expected
    assert app.read_bytes()==original
    old=path.read_bytes()
    server_src=tmp_path/"bad.bee"
    # Compile outside the consumer's manifest.
    independent=tmp_path/"provider";independent.mkdir();(independent/"b.toml").write_text('[language]\nedition="0.33"')
    server_src=independent/"bad.bee";server_src.write_text('fn tariff(n: Int) -> Int pure = n * 3\n')
    invoke(engine,"build",server_src,"--target","bir","-o",lib)
    assert "E_API_BEHAVIOR" in invoke(*CLI,"build",app,"--target","native","-o",path,env=env,ok=False)
    assert path.read_bytes()==old and invoke(path,text="bees")==expected
    server_src.write_text('fn tariff(s: Text) -> Int pure = len(s)\n')
    invoke(engine,"build",server_src,"--target","bir","-o",lib)
    assert "E_API_SIGNATURE" in invoke(engine,"build",app,"-o",path,ok=False)
    assert path.read_bytes()==old and app.read_bytes()==original


def test_hosted_large_library_and_new_b_library(engine,tmp_path):
    pytest.importorskip("numpy")
    app,_,env=project(tmp_path,engine)
    (tmp_path/"b.toml").write_text((tmp_path/"b.toml").read_text().replace('0.20.1','0.33'))
    app.write_text('use py:numpy as np\nfn price(n: Int) -> Int pure = n + n\n'
                   'print np.sum(np.arange(1000000))\nprint price(4)\n')
    assert invoke(*CLI,"run",app,env=env).splitlines()==["499999500000","8"]
