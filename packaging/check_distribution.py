"""Exercise the downloaded tools with no languages on PATH; preserve modes in the archive."""
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

root = Path(__file__).resolve().parents[1]
bundle = root / "dist/b-tools"
exe = ".exe" if os.name == "nt" else ""
engine = Path(os.environ["BVM"]).resolve()
runner_name = os.environ.get("BVM_PURE")
runner = Path(runner_name).resolve(strict=True) if runner_name else None
if runner is not None:
    receipt = runner.with_name("bvm-pure.sha256")
    with runner.open("rb") as stream:
        assert receipt.read_text(encoding="ascii").strip() == f"{file_digest(stream, 'sha256').hexdigest()}  {runner.name}"

env = {**os.environ, "PATH": "", "PYTHONPATH": "", "PYTHONHOME": ""}
env.pop("BVM", None)
with tempfile.TemporaryDirectory() as work:
    tmp = Path(work)
    source = root / "tests/native_fixtures/preview_lexical_contract.bee"
    proof = subprocess.check_output(
        [bundle / ("b" + exe), "check", source, "--edition", "0.39-preview",
         "--strict", "--require-proofs", "--json"], env=env, text=True,
    )
    report = json.loads(proof)
    assert report["status"] == "accepted"
    assert {ob["status"] for ob in report["contract_analysis"]["obligations"]} == {"proved"}
    # Exercise staging, execution and export from the installed bundle
    # outside the repository. Neither call can import from the source tree.
    numeric = tmp / "numeric.bee"
    numeric.write_text(
        "record Sample { value: Float }\n"
        "let r = Sample(keep_between(3, 0, 10.0))\n"
        "print r.value\n"
        "print total([1.0, 10000000000000000.0, -10000000000000000.0])\n",
        encoding="utf-8",
    )
    tool = bundle / ("b" + exe)
    args = [numeric, "--edition", "0.39-preview"]
    assert subprocess.check_output([tool, "run", *args], env=env, cwd=tmp, text=True).splitlines() == ["3", "1.0"]
    for target in ("js", "js-exact"):
        dest = tmp / (target + ".js")
        subprocess.run([tool, "build", *args, "--target", target, "-o", dest], env=env, cwd=tmp, check=True)
        assert dest.stat().st_size > 0
    # A downloaded CLI checks Preview subpaths without Node or npm installed.
    subpath_source = tmp / "npm_subpath.bee"
    subpath_source.write_text(
        'use js:"@example/tool/items" as items\n'
        'foreign items.label(Text) -> Text\n'
        'print items.label("demo")\n', encoding="utf-8",
    )
    check_subpath = [bundle / ("b" + exe), "check", subpath_source, "--strict", "--edition"]
    subprocess.run([*check_subpath, "0.39-preview"], env=env, check=True)
    earlier = subprocess.run([*check_subpath, "0.38"], env=env, capture_output=True)
    assert earlier.returncode != 0 and b"E_IMPORT" in earlier.stderr, earlier
    for name, command in (("reference", bundle / ("b" + exe)), ("native", engine)):
        out = tmp / (name + exe)
        subprocess.run([command, "build", root / "tests/native_fixtures/scale.bee", "--edition", "0.20.1",
                        "--target", "native", "-o", out], env=env, check=True)
        assert subprocess.check_output([out], env=env, text=True).splitlines() == ["2.0"]
    # The preview stages host adapter sources even for a pure Bee program.
    preview_source = tmp / "preview.bee"
    preview_source.write_text("print 42\n", encoding="utf-8")
    binary_source = tmp / "binary_input.bee"
    binary_source.write_text(
        "print next_line()\nprint write_typed_json(read_bytes())\n",
        encoding="utf-8",
    )
    binary_result = subprocess.check_output(
        [bundle / ("b" + exe), "run", binary_source, "--edition", "0.39-preview"],
        input=b"header\r\n\x00\xff\x80", env=env,
    ).splitlines()
    assert binary_result[0] == b"header"
    assert json.loads(binary_result[1]) == [0, 255, 128]
    decimal_source = tmp / "decimal_input.bee"
    decimal_source.write_text("print as_decimal(read_input())\n", encoding="utf-8")
    decimal_result = subprocess.check_output(
        [bundle / ("b" + exe), "run", decimal_source, "--edition", "0.39-preview"],
        input="\U00011f54.\U00011f55".encode("utf-8"), env=env,
    )
    assert decimal_result.splitlines() == [b"4.5"]
    case_source = tmp / "case.bee"
    case_source.write_text("print quiet_text(read_input())\n", encoding="utf-8")
    case_result = subprocess.check_output(
        [bundle / ("b" + exe), "run", case_source, "--edition", "0.39-preview"],
        input="\u1c89 AΣ".encode("utf-8"), env=env,
    )
    assert case_result.splitlines() == ["\u1c89 aς".encode("utf-8")]
    trim_source = tmp / "trim.bee"
    trim_js = tmp / "trim.cjs"
    trim_source.write_text("print strip(read_input())\n", encoding="utf-8")
    subprocess.run([bundle / ("b" + exe), "build", trim_source, "--edition", "0.39-preview",
                    "--target", "js", "-o", trim_js], env=env, check=True)
    trim_output = trim_js.read_text(encoding="utf-8")
    assert r"\u0085" in trim_output and "return s.trim();" not in trim_output
    json_source = tmp / "json_input.bee"
    json_source.write_text("let value: Text = read_json(read_input())\nprint value\n", encoding="utf-8")
    sealed = tmp / "reading.hive"
    subprocess.run([bundle / ("b" + exe), "build", json_source, "--edition", "0.39-preview",
                    "--target", "hive", "-o", sealed], env=env, check=True)
    json_source.unlink()
    replay = [bundle / ("b" + exe), "run", sealed]
    assert subprocess.check_output(replay, input=rb'"\ud83d\ude00"', env=env).splitlines() == ["😀".encode()]
    fault = subprocess.run(replay, input=rb'"\ud800"', env=env, capture_output=True)
    assert fault.returncode == 1 and not fault.stdout and b"unpaired Unicode surrogate" in fault.stderr
    preview = tmp / ("preview" + exe)
    subprocess.run([bundle / ("b" + exe), "build", preview_source, "--edition", "0.39-preview",
                    "--target", "native", "-o", preview], env=env, check=True)
    assert subprocess.check_output([preview], env=env, text=True).splitlines() == ["42"]
    # Frozen editions also receive the raw Python bridge sources and the
    # asyncio runtime, even when the recipient has no system Python on PATH.
    (tmp / "async_fixture.py").write_text(
        "import asyncio\nasync def answer() -> int:\n    await asyncio.sleep(0)\n    return 1250\n",
        encoding="utf-8",
    )
    coroutines = tmp / "async_demo.bee"
    coroutines.write_text("use py:async_fixture as p\nprint p.answer()\n", encoding="utf-8")
    observed = subprocess.check_output(
        [bundle / ("b" + exe), "run", coroutines, "--edition", "0.39-preview", "--strict"],
        env=env, text=True,
    )
    assert observed.splitlines() == ["1250"]
with tarfile.open(root / "dist" / f"b-tools-{sys.argv[1]}.tar.gz", "w:gz") as archive:
    archive.add(bundle, arcname="b-tools")
    archive.add(engine, arcname="b-tools/bvm" + exe)
    if runner is not None:
        archive.add(runner, arcname="b-tools/" + runner.name)
        archive.add(receipt, arcname="b-tools/bvm-pure.sha256")
