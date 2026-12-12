"""Replace a sealed pure-Bee library without original source files."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import zlib
from zipfile import ZipFile

import pytest

from b_lang import native


@pytest.mark.parametrize("required_data", [False, True])
def test_hive_replacement_reuses_sealed_invoice_examples(tmp_path, required_data):
    bvm = native.engine()

    def call(*args, expected=0, message=None, stdin=None):
        out = subprocess.run([bvm, *map(str, args)], cwd=tmp_path, text=True,
                             capture_output=True, timeout=30, input=stdin)
        assert out.returncode == expected, out
        if message:
            assert message in out.stderr, out
        return out.stdout

    def compile_library(file, operation):
        source = tmp_path / (file + ".bee")
        source.write_text(operation, encoding="utf-8")
        call("build", source, "--edition", "0.38", "--target", "comb", "-o", file + ".comb")
        source.unlink()
        return file + ".comb"

    old = compile_library("baseline", "fn levy(n: Int) -> Int pure = n * 2\n")
    good = compile_library("valid", "fn levy(n: Int) -> Int pure = n + n\n")
    wrong = compile_library("wrong", "fn levy(n: Int) -> Int pure = n * 3\n")
    signature = compile_library("signature", "fn levy(n: Text) -> Int pure = 0\n")
    source = tmp_path / "invoice.bee"
    source.write_text("print rates.levy(125)\n" + ("print next_line()\n" if required_data else ""), encoding="utf-8")
    examples = tmp_path / "invoice-examples.json"
    examples.write_text(json.dumps({"rates.levy": [{"args": [125], "output": 250},
                                                   {"args": [-8], "output": -16}]}), encoding="utf-8")
    build = ["build", source, "--edition", "0.38", "--target", "hive", "--library", f"rates={old}"]
    requirements = ["Ledger data on stdin"] if required_data else []
    if required_data:
        build += ["--requires", requirements[0]]
    call(*build, "-o", "old.hive", "--examples", examples)
    call(*build, "-o", "untested.hive")
    source.unlink()
    examples.unlink()
    (tmp_path / old).unlink()

    def receipt(file):
        return hashlib.sha256((tmp_path / file).read_bytes()).hexdigest()

    sealed = receipt("old.hive")

    def replace(candidate, old="old.hive", digest=sealed, pin=None, show=False, **expect):
        flags = [] if pin is None else ["--expect-library-sha256", f"rates={pin}"]
        return call("replace-hive-library", *(["--print-sha256"] if show else []),
                    "--expect-sha256", digest, old, "--library",
                    f"rates={candidate}", *flags, "-o", "new.hive", **expect)

    replace(good, digest="0" * 64, expected=1, message="SHA-256 mismatch")
    replace(good, old="untested.hive", digest=receipt("untested.hive"), expected=1,
            message="no sealed examples for rates.levy")
    replace(signature, expected=1, message="E_API_SIGNATURE")
    replace(wrong, expected=1, message="expected 250, observed 375")
    assert not (tmp_path / "new.hive").exists() and receipt("old.hive") == sealed

    # Same program, different distributed bytes: examples alone accept either.
    approved = receipt(good)
    alternative = tmp_path / "alternative.comb"
    alternative.write_bytes((tmp_path / good).read_bytes() + b"\n")
    assert not replace(alternative.name, pin=approved, show=True, expected=1,
                       message="replacement Comb SHA-256 mismatch")
    assert not (tmp_path / "new.hive").exists() and receipt("old.hive") == sealed
    assert not replace(alternative.name)
    without_pin = (tmp_path / "new.hive").read_bytes()
    (tmp_path / "new.hive").unlink()
    alternative.unlink()
    printed = replace(good, pin=approved.upper(), show=True)
    assert (tmp_path / "new.hive").read_bytes() == without_pin
    newer = receipt("new.hive")
    assert printed == newer + "\n"
    assert newer != sealed
    def zip_parts(file):
        with ZipFile(tmp_path / file) as archive:
            manifest = json.loads(archive.read("bpack.json"))
            spec = manifest["targets"][0]["files"][0]
            key = "blobs/" + spec["sha256"]
            assert set(archive.namelist()) == {"bpack.json", key}
            return manifest, key, archive.read(key)

    if required_data:
        left, key, old_raw = zip_parts("old.hive")
        right, _, new_raw = zip_parts("new.hive")
        for manifest, raw in ((left, old_raw), (right, new_raw)):
            assert manifest["external_requirements"] == requirements
            leaf = manifest["targets"][0]["files"][0]
            assert leaf.pop("sha256") == hashlib.sha256(raw).hexdigest()
            assert leaf.pop("size") == len(raw)
        assert left == right
        a, b = map(json.loads, (old_raw, new_raw))
        (tmp_path / "new.hive").rename(tmp_path / "verified.hive")
        for variant in ("extra", "metadata", "different-edition", "hosted"):
            with ZipFile(tmp_path / "old.hive") as source_zip:
                manifest = json.loads(source_zip.read("bpack.json"))
            with ZipFile(tmp_path / "unsupported.hive", "w") as archive:
                if variant == "extra":
                    extra = b"unrelated data"
                    archive.writestr("blobs/" + hashlib.sha256(extra).hexdigest(), extra)
                elif variant == "metadata":
                    manifest["future_requirement"] = ["must not be discarded"]
                elif variant == "different-edition":
                    manifest["edition"] = "0.37"
                elif variant == "hosted":
                    manifest["targets"][0]["arch"] = "amd64"
                archive.writestr("bpack.json", json.dumps(manifest))
                archive.writestr(key, old_raw)
            message = {"metadata": "cannot preserve Hive manifest", "different-edition": "language edition does not match"}.get(
                variant, "single-program portable Bee Hive")
            replace(good, old="unsupported.hive", digest=receipt("unsupported.hive"), expected=1, message=message)
            assert not (tmp_path / "new.hive").exists()
        (tmp_path / "verified.hive").rename(tmp_path / "new.hive")
    else:
        a, b = [json.loads(zlib.decompress((tmp_path / file).read_bytes()[6:], -15))
                for file in ("old.hive", "new.hive")]
    assert a["modules"].pop("rates") != b["modules"].pop("rates")
    assert a == b  # Client, edition, examples and any other libraries are unchanged.
    assert not replace(wrong, show=True, expected=1, message="output must be a new path")
    assert receipt("new.hive") == newer and receipt("old.hive") == sealed
    for candidate in (good, wrong, signature):
        (tmp_path / candidate).unlink()
    stdin = "ledger-file-v2\n" if required_data else None
    output = "250\n" + (stdin or "")
    assert call("run", "--expect-sha256", sealed, "old.hive", stdin=stdin) == output
    assert call("run", "--expect-sha256", newer, "new.hive", stdin=stdin) == output


def test_hive_replacement_batches_two_related_libraries_or_publishes_neither(tmp_path):
    bvm = native.engine()

    def call(*args, expected=0, message=None):
        out = subprocess.run([bvm, *map(str, args)], cwd=tmp_path, text=True,
                             capture_output=True, timeout=30)
        assert out.returncode == expected, out
        if message:
            assert message in out.stderr, out
        return out.stdout

    programs = {
        "tariff_old": "fn fee(n: Int) -> Int pure = n * 2",
        "tariff_new": "fn fee(n: Int) -> Int pure = n + n",
        "shipping_old": "fn delivery(n: Int) -> Int pure = n + 4",
        "shipping_new": "fn delivery(n: Int) -> Int pure = 4 + n",
        "shipping_wrong": "fn delivery(n: Int) -> Int pure = n + 5",
    }
    for name, program in programs.items():
        src = tmp_path / (name + ".bee")
        src.write_text(program + "\n", encoding="utf-8")
        call("build", src, "--edition", "0.38", "--target", "comb", "-o", name + ".comb")
        src.unlink()
    source = tmp_path / "quote.bee"
    source.write_text("print tariff.fee(125) + shipping.delivery(12)\n", encoding="utf-8")
    examples = tmp_path / "approved.json"
    examples.write_text(json.dumps({"tariff.fee": [{"args": [125], "output": 250}],
                                    "shipping.delivery": [{"args": [12], "output": 16}]}), encoding="utf-8")
    call("build", source, "--edition", "0.38", "--target", "hive", "--examples", examples,
         "--library", "tariff=tariff_old.comb", "--library", "shipping=shipping_old.comb",
         "-o", "old.hive")
    source.unlink()
    examples.unlink()
    for name in ("tariff_old", "shipping_old"):
        (tmp_path / (name + ".comb")).unlink()
    original = (tmp_path / "old.hive").read_bytes()
    receipt = hashlib.sha256(original).hexdigest()
    prefix = ("replace-hive-library", "--expect-sha256", receipt, "old.hive", "--library", "tariff=tariff_new.comb")
    call(*prefix, "--library", "shipping=shipping_wrong.comb", "-o", "new.hive",
         expected=1, message="shipping.delivery on [12]: expected 16, observed 17")
    call(*prefix, "--library", "tariff=tariff_new.comb", "-o", "new.hive",
         expected=1, message="duplicate replacement for tariff")
    assert not (tmp_path / "new.hive").exists() and (tmp_path / "old.hive").read_bytes() == original

    tar = hashlib.sha256((tmp_path / "tariff_new.comb").read_bytes()).hexdigest()
    ship = hashlib.sha256((tmp_path / "shipping_new.comb").read_bytes()).hexdigest()
    for flags, message in (
        (["--expect-library-sha256", f"tariff={tar}"], "missing library receipt for shipping"),
        (["--expect-library-sha256", f"unrelated={tar}"], "library receipt without replacement"),
        (["--expect-library-sha256", f"tariff={tar}"] * 2, "duplicate library receipt for tariff"),
        (["--expect-library-sha256", "tariff=invalid"], "bvm replace-hive-library"),
        (["--expect-library-sha256", f"tariff={tar}", "--expect-library-sha256",
          f"shipping={'0' * 64}"], "shipping: replacement Comb SHA-256 mismatch"),
    ):
        call(*prefix, "--library", "shipping=shipping_new.comb", *flags, "-o", "new.hive",
             expected=1, message=message)
        assert not (tmp_path / "new.hive").exists() and (tmp_path / "old.hive").read_bytes() == original
    call(*prefix, "--expect-library-sha256", f"shipping={ship}",
         "--library", "shipping=shipping_new.comb", "--expect-library-sha256", f"tariff={tar}",
         "-o", "new.hive")
    new = (tmp_path / "new.hive").read_bytes()
    call("replace-hive-library", "--expect-sha256", receipt, "old.hive",
         "--library", "shipping=shipping_new.comb", "--library", "tariff=tariff_new.comb",
         "-o", "reverse.hive")
    assert (tmp_path / "reverse.hive").read_bytes() == new
    before, after = [json.loads(zlib.decompress(payload[6:], -15)) for payload in (original, new)]
    for alias in ("tariff", "shipping"):
        assert before["modules"].pop(alias) != after["modules"].pop(alias)
    assert before == after
    for name in ("tariff_new", "shipping_new", "shipping_wrong"):
        (tmp_path / (name + ".comb")).unlink()
    assert call("run", "old.hive") == call("run", "new.hive") == "266\n"


@pytest.mark.parametrize("portable_zip", [False, True], ids=["compact", "zip"])
def test_hive_replacement_can_gate_on_approved_whole_program_outputs(tmp_path, portable_zip):
    bvm = native.engine()

    def call(*args, stdin=None, expected=0, diagnostic=""):
        result = subprocess.run([bvm, *map(str, args)], cwd=tmp_path, input=stdin, capture_output=True, timeout=30)
        assert result.returncode == expected and diagnostic.encode() in result.stderr, result
        return result.stdout

    def sha(file):
        return hashlib.sha256((tmp_path / file).read_bytes()).hexdigest()

    for name, operation in {
        "original": "n * 2",
        "same": "n + n",
        "changed": "if n >= 500 then n * 3 else n * 2",
    }.items():
        source = tmp_path / "provider.bee"
        source.write_text(f"fn rate(n: Int) -> Int pure = {operation}\n", encoding="utf-8")
        call("build", source, "--edition", "0.38", "--target", "comb", "-o", name + ".comb")
        source.unlink()
    app, examples = tmp_path / "ledger.bee", tmp_path / "examples.json"
    app.write_text('let n: Int = read_json(next_line())\nprint rates.rate(n) + 9\n', encoding="utf-8")
    examples.write_text('{"rates.rate":[{"args":[125],"output":250},{"args":[-8],"output":-16}]}', encoding="utf-8")
    requirements = ["--requires", "Invoice count on stdin"] if portable_zip else []
    call("build", app, "--edition", "0.38", "--target", "hive", "--library", "rates=original.comb",
         "--examples", examples, *requirements, "-o", "approved.hive")
    app.unlink()
    examples.unlink()
    (tmp_path / "original.comb").unlink()
    parent_sha = sha("approved.hive")
    assert (tmp_path / "approved.hive").read_bytes().startswith(b"PK") == portable_zip

    fixture = tmp_path / "cases.json"
    fixture.write_text(json.dumps([{"stdin": "125\n", "stdout": "259\n"},
                                   {"stdin": "600\n", "stdout": "1209\n"}]), encoding="utf-8")
    case_sha = sha("cases.json")
    prefix = ("replace-hive-library", "--print-sha256", "--expect-sha256", parent_sha, "approved.hive")

    def replace(library, output, *, proof=case_sha, pinned=True, **options):
        flags = ["--expect-library-sha256", f"rates={sha(library)}"] if pinned else []
        if proof is not None:
            flags += ["--verify-stdio", f"{proof}={fixture.name}"]
        return call(*prefix, "--library", f"rates={library}", *flags, "-o", output, **options)

    assert replace("changed.comb", "per-call.hive", proof=None).strip() == sha("per-call.hive").encode()
    assert call("run", "per-call.hive", stdin=b"600\n") == b"1809\n"
    assert not replace("changed.comb", "blocked.hive", expected=1,
                       diagnostic="case 2: replacement stdout differs")
    assert not replace("same.comb", "blocked.hive", pinned=False, expected=1,
                       diagnostic="require receipts for all replacement")
    assert not replace("same.comb", "blocked.hive", proof="0" * 64, expected=1, diagnostic="cases SHA-256")
    fixture.write_text('[{"stdin":"600\\n","stdout":"wrong\\n"}]', encoding="utf-8")
    assert not replace("same.comb", "blocked.hive", proof=sha("cases.json"), expected=1,
                       diagnostic="case 1: baseline stdout differs")
    fixture.write_text('[{"stdin":"600\\n","stdout":null}]', encoding="utf-8")
    assert not replace("same.comb", "blocked.hive", proof=sha("cases.json"), expected=1,
                       diagnostic="require stdin and stdout")
    fixture.write_text(json.dumps([{"stdin": "125\n", "stdout": "259\n"},
                                   {"stdin": "600\n", "stdout": "1209\n"}]), encoding="utf-8")
    receipt = replace("same.comb", "verified.hive")
    assert receipt.strip() == sha("verified.hive").encode()
    assert not (tmp_path / "blocked.hive").exists()
    assert not list(tmp_path.glob(".bee-replace-library-*"))
    assert sha("approved.hive") == parent_sha
    for library in ("same.comb", "changed.comb", "cases.json"):
        (tmp_path / library).unlink()
    for bundle in ("approved.hive", "verified.hive"):
        assert call("run", "--expect-sha256", sha(bundle), bundle, stdin=b"600\n") == b"1209\n"


@pytest.mark.parametrize("requires", [[], ["--requires", "Ledger data on stdin"]], ids=["compact", "zip"])
def test_hive_replacement_preserves_approved_errors(tmp_path, requires, monkeypatch):
    engine = native.engine()

    def call(*args, expected=0, diagnostic=b""):
        result = subprocess.run([engine, *args], cwd=tmp_path, capture_output=True, timeout=30)
        assert result.returncode == expected and diagnostic in result.stderr, result
        if expected:
            assert not result.stdout and b"Precondition" not in result.stderr, result
        return result.stdout

    def digest(file):
        return hashlib.sha256((tmp_path / file).read_bytes()).hexdigest()

    # Each candidate satisfies the sealed positive example. A renamed guard
    # changes the diagnostic on negative input. Dropping it allows a bad value.
    guard = "fn valid(n: Int) -> Int pure requires n >= 0 = n\n"
    old = guard + "fn rate(n: Int) -> Int pure = valid(n) * 2\n"
    for name, program in {
        "original": old,
        "same": old.replace(" * 2", " + n"),
        "renamed": old.replace("valid", "nonnegative"),
        "silent": "fn rate(n: Int) -> Int pure = n * 2\n",
    }.items():
        source = tmp_path / "provider.bee"
        source.write_text(program, encoding="utf-8")
        call("build", source, "--edition", "0.38", "--target", "comb", "-o", name + ".comb")
        source.unlink()
    source = tmp_path / "ledger.bee"
    source.write_text('let n: Int = read_json(next_line())\nprint "ledger"\nprint rates.rate(n) + 9\n',
                      encoding="utf-8")
    examples = tmp_path / "examples.json"
    examples.write_text('{"rates.rate":[{"args":[125],"output":250}]}', encoding="utf-8")
    call("build", source, "--edition", "0.38", "--target", "hive", "--library", "rates=original.comb",
         "--examples", examples, *requires, "-o", "old.hive")
    source.unlink()
    examples.unlink()
    (tmp_path / "original.comb").unlink()
    original = digest("old.hive")

    def replace(name, **options):
        return call("replace-hive-library", "--print-sha256", "--expect-sha256", original, "old.hive",
                    "--library", f"rates={name}.comb", "--expect-library-sha256", f"rates={digest(name + '.comb')}",
                    "--verify-stdio", f"{digest('checks.json')}=checks.json", "-o", "new.hive", **options)

    cases = [{"stdin": "125\n", "stdout": "ledger\n259\n"},
             {"stdin": "-1\n", "stdout": "ledger\n", "stderr": "E_CONTRACT: Precondition of valid failed\n"}]
    checks = tmp_path / "checks.json"
    checks.write_text(json.dumps(cases), encoding="utf-8")
    monkeypatch.setenv("BEE_HIVE_TIMING", "1")
    replace("renamed", expected=1, diagnostic=b"case 2: replacement stderr differs")
    replace("silent", expected=1, diagnostic=b"case 2: replacement")
    checks.write_text(json.dumps([{**cases[1], "stdout": "ledger\nextra"}]), encoding="utf-8")
    replace("same", expected=1, diagnostic=b"case 1: baseline stdout differs")
    assert not (tmp_path / "new.hive").exists() and digest("old.hive") == original

    checks.write_text(json.dumps(cases), encoding="utf-8")
    result = replace("same")
    approved = digest("new.hive")
    assert result == (approved + "\n").encode() and approved != original
    call("check-hive-stdio", original + "=old.hive", approved + "=new.hive", digest("checks.json") + "=checks.json")
    assert digest("old.hive") == original and not list(tmp_path.glob(".bee-replace-library-*"))
    checks.unlink()
    for library in tmp_path.glob("*.comb"):
        library.unlink()
    deliveries = [("old.hive", original), ("new.hive", approved)]
    clean = os.environ.get("BEE_CLEAN_RECIPIENT") == "1"
    if clean and not requires:
        # Preserve the engine bytes too. A portable Hive by itself only pins
        # the program, its edition and linked libraries.
        for archive, receipt in deliveries.copy():
            snapshot = "snapshot-" + archive
            call("pack", "--expect-sha256", receipt, archive, "program")
            binary = digest("program")
            call("recover", "program", "-o", snapshot, "--executable-snapshot", "--expect-sha256", binary, "--new")
            (tmp_path / "program").unlink()
            pinned = digest(snapshot)
            call("export-native", snapshot, "-o", "restored", "--expect-sha256", pinned, "--new")
            assert digest("restored") == binary
            (tmp_path / "restored").unlink()
            deliveries.append((snapshot, pinned))
    for archive, receipt in deliveries:
        flags = ("--expect-sha256", receipt)
        cache = tmp_path / (archive + ".cache")
        env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(cache)}
        if os.name == "nt":
            env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path),
                       TMP=str(tmp_path), TEMP=str(tmp_path))
        for row in cases:
            if clean:
                from scripts.offline_recipient import run
                replay = run(Path(engine), tmp_path / archive, *flags, stdin=row["stdin"].encode())
            else:
                replay = subprocess.run([engine, "run", *flags, archive], cwd=tmp_path, env=env,
                                        input=row["stdin"].encode(), capture_output=True, timeout=30)
            assert (replay.returncode, replay.stdout, replay.stderr) == (
                int("stderr" in row), row["stdout"].encode(), row.get("stderr", "").encode()), replay
        if clean:
            # One local process per observation, through exit. Keep namespace
            # provisioning out of launch costs. The OS page cache is warm.
            assert not cache.exists()
            layout = "snapshot" if archive.startswith("snapshot-") else "zip" if requires else "compact"
            record = {"hive": archive, "layout": layout, "sha256": receipt,
                      "hive_bytes": (tmp_path / archive).stat().st_size, "engine_bytes": Path(engine).stat().st_size,
                      "engine_sha256": digest(Path(engine).resolve())}
            for phase in ("empty_cache_ms", "repeat_ms"):
                start = time.perf_counter_ns()
                proc = subprocess.run([engine, "run", *flags, archive], cwd=tmp_path, env=env,
                                      input=b"125\n", capture_output=True, timeout=30)
                record[phase] = (time.perf_counter_ns() - start) / 1e6
                assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"ledger\n259\n", b""), proc
            print("\n" + json.dumps(record, sort_keys=True))


def test_publish_prebuilt_hive_replays_before_atomic_receipt(tmp_path):
    """No sources, builder or library project remain when the release is approved."""
    from concurrent.futures import ThreadPoolExecutor

    engine = Path(native.engine()).resolve()
    source = tmp_path / "ledger.bee"
    expr = "fn rate(n: Int) -> Int pure requires n >= 0 = n * 2\n"
    driver = "let n: Int = read_json(next_line())\nprint rate(n)\n"
    for name, operation, flags in (
        ("old", expr, []),
        ("same", expr.replace("n * 2", "n + n"), []),
        ("different", expr.replace("n * 2", "n * 3"), []),
        ("silent", expr.replace(" requires n >= 0", ""), []),
        ("external", expr, ["--requires", "remote ledger"]),
    ):
        source.write_text(operation + driver, encoding="utf-8")
        subprocess.run([engine, "build", source, "--edition", "0.39-preview", "--target", "hive",
                        *flags, "-o", name + ".hive"], cwd=tmp_path, check=True, timeout=30)
    source.unlink()
    # Publishing both targets would implicitly approve one we never executed.
    with ZipFile(tmp_path / "external.hive") as archive, ZipFile(tmp_path / "multi.hive", "w") as multi:
        metadata = json.loads(archive.read("bpack.json"))
        metadata["external_requirements"] = []
        metadata["targets"].append({**metadata["targets"][0], "os": "linux", "arch": "arm64"})
        multi.writestr("bpack.json", json.dumps(metadata))
        for name in archive.namelist():
            if name != "bpack.json":
                multi.writestr(name, archive.read(name))
    cases = tmp_path / "checks.json"
    cases.write_text(json.dumps([{"stdin": "41\n", "stdout": "82\n"},
                                 {"stdin": "-1\n", "stdout": "",
                                  "stderr": "E_CONTRACT: Precondition of rate failed\n"}]), encoding="utf-8")
    inputs = {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}
    receipts = {name: hashlib.sha256(data).hexdigest() for name, data in inputs.items()}
    release = tmp_path / "published.hive"
    env = {"PATH": "", "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path), TEMP=str(tmp_path))

    def publish(name, bad=None, dest=release):
        artifacts = ("old.hive", name + ".hive", cases.name)
        args = [("0" * 64 if index == bad else receipts[item]) + "=" + item for index, item in enumerate(artifacts)]
        return subprocess.run([engine, "check-hive-stdio", *args, "--publish", dest], cwd=tmp_path,
                              env=env, capture_output=True, timeout=30)

    for name, bad, error in (
        ("same", 0, b"baseline: Hive SHA-256 mismatch"),
        ("same", 1, b"candidate: Hive SHA-256 mismatch"),
        ("same", 2, b"cases SHA-256 mismatch"),
        ("different", None, b"case 1: candidate stdout differs"),
        ("silent", None, b"case 2: candidate"),
        ("external", None, b"same edition, requirements"),
        ("multi", None, b"single target"),
    ):
        rejected = publish(name, bad)
        assert rejected.returncode == 1 and not rejected.stdout and error in rejected.stderr, rejected
        assert not release.exists() and not list(tmp_path.glob(".bee-pinned-*"))
    assert publish("same", dest="old.hive").returncode == 1
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(publish, ["same", "same"]))
    assert sorted(result.returncode for result in results) == [0, 1], results
    accepted, = [result for result in results if result.returncode == 0]
    assert not accepted.stderr and not next(r.stdout for r in results if r.returncode)
    assert json.loads(accepted.stdout) == {
        "format": "bee-hive-publication-v1", "engine_sha256": hashlib.sha256(engine.read_bytes()).hexdigest(),
        "baseline_sha256": receipts["old.hive"], "hive_sha256": receipts["same.hive"],
        "cases_file_sha256": receipts[cases.name], "case_count": 2, "edition": "0.39-preview",
        "target": "any/any", "standalone": False,
    }
    assert {name: (tmp_path / name).read_bytes() for name in inputs} == inputs
    assert release.read_bytes() == inputs["same.hive"] != inputs["old.hive"]
    (tmp_path / "same.hive").write_bytes(b"discarded staging copy")
    assert release.read_bytes() == inputs["same.hive"] and not list(tmp_path.glob(".bee-pinned-*"))

    proof = tmp_path / "receipt.json"
    proof.write_bytes(accepted.stdout)

    def consume(command, *args, pin=None):
        pin = pin or hashlib.sha256(proof.read_bytes()).hexdigest()
        return subprocess.run([engine, command, "--publication", pin + "=" + proof.name, *args],
                              cwd=tmp_path, env=env, input=b"23\n", capture_output=True, timeout=30)

    for args in [(release,), ("--baseline", "old.hive")]:
        assert consume("verify", *args).returncode == 0
        applied = consume("run", *args)
        assert (applied.returncode, applied.stdout, applied.stderr) == (0, b"46\n", b""), applied
    for args in [("old.hive",), ("--baseline", release)]:
        rejected = consume("run", *args)
        assert rejected.returncode == 1 and not rejected.stdout and b"SHA-256 mismatch" in rejected.stderr
    rejected = consume("run", release, pin="0" * 64)
    assert rejected.returncode == 1 and not rejected.stdout and b"receipt SHA-256 mismatch" in rejected.stderr
    for original, changed, reason in [
        (receipts["same.hive"].encode(), b"0" * 64, b"Hive SHA-256 mismatch"),
        (hashlib.sha256(engine.read_bytes()).hexdigest().encode(), b"0" * 64, b"publication engine"),
        (b"0.39-preview", b"0.38", b"edition or target mismatch"),
        (b"any/any", b"linux/arm64", b"edition or target mismatch"),
        (b'"case_count":2', b'"case_count":1,"case_count":2', b"noncanonical"),
        (b'"case_count":2', b'"case_count":0', b"invalid publication receipt"),
    ]:
        proof.write_bytes(accepted.stdout.replace(original, changed))
        for command in ("run", "verify"):
            rejected = consume(command, release)
            assert rejected.returncode == 1 and not rejected.stdout and reason in rejected.stderr, rejected
    assert (tmp_path / "old.hive").read_bytes() == inputs["old.hive"]
    assert release.read_bytes() == inputs["same.hive"] and not list(tmp_path.glob(".bee-pinned-*"))
    if os.environ.get("BEE_CLEAN_RECIPIENT") == "1":
        from scripts.offline_recipient import run
        for path, key in [(release, "same.hive"), (tmp_path / "old.hive", "old.hive")]:
            replay = run(engine, path, "--expect-sha256", receipts[key], stdin=b"23\n")
            assert (replay.returncode, replay.stdout, replay.stderr) == (0, b"46\n", b""), replay
            pin = hashlib.sha256(accepted.stdout).hexdigest() + "=/receipt.json"
            args = ["--publication", pin] + (["--baseline"] if key == "old.hive" else [])
            replay = run(engine, path, *args, stdin=b"23\n", publication=accepted.stdout)
            assert (replay.returncode, replay.stdout, replay.stderr) == (0, b"46\n", b""), replay
            rejected = run(engine, path, *args, stdin=b"23\n", publication=accepted.stdout + b"\n")
            assert rejected.returncode == 1 and not rejected.stdout and b"receipt SHA-256 mismatch" in rejected.stderr


def test_new_links_reject_both_console_encodings_but_replay_old_hive(tmp_path):
    import sys

    vm = native.engine()
    edition = "0.39-preview"

    def run(*args, expected=0, data=b""):
        result = subprocess.run([vm, *args], cwd=tmp_path, input=data, capture_output=True, timeout=30)
        assert result.returncode == expected, result
        if expected:
            assert b"E_LIBRARY:" in result.stderr and b"reads application input" in result.stderr, result
        return result.stdout

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    # The uncompressed Comb was emitted by ac44a5a before publication checks
    # treated the reference compiler's input words like the standalone ones.
    old_comb = Path(__file__).with_name("native_fixtures") / "preview-input-library-v3.bir"
    stream = zlib.compress(old_comb.read_bytes(), wbits=-15)
    historical = tmp_path / "historical.hive"
    historical.write_bytes(b"B2" + zlib.crc32(stream).to_bytes(4, "little") + stream)
    original_receipt = digest(historical)
    assert run("run", "--expect-sha256", original_receipt, historical, data=b"other") == b"5\n\n"

    run("build", old_comb, "--target", "hive", "-o", "blocked.hive", expected=1)
    assert not (tmp_path / "blocked.hive").exists()

    provider = tmp_path / "provider.bee"
    provider.write_text("fn echo(n: Int) -> Int = n\n", encoding="utf-8")
    run("build", provider, "--edition", edition, "--target", "comb", "-o", "clean.comb")
    client = tmp_path / "app.bee"
    client.write_text("print rates.echo(3)\nprint read_input()\n", encoding="utf-8")
    checks = tmp_path / "cases.json"
    checks.write_text('{"rates.echo":[{"args":[3],"output":3}]}', encoding="utf-8")
    baseline = tmp_path / "approved.hive"
    build = ["build", client, "--edition", edition, "--target", "hive", "--examples", checks]
    run(*build, "--library", "rates=clean.comb", "-o", baseline)
    receipt = digest(baseline)
    # A wrapper library must not obscure input reads from a nested module.
    wrapper = json.loads(old_comb.read_bytes())
    wrapper["statements"] = wrapper["statements"][:1]
    (tmp_path / "wrapper.comb").write_text(json.dumps(wrapper), encoding="utf-8")
    run(*build, "--library", "rates=clean.comb", "--library", "extra=wrapper.comb",
        "-o", "blocked.hive", expected=1)
    assert not (tmp_path / "blocked.hive").exists()

    provider.write_text('fn echo(n: Int) -> Int = if read_input() == "other" then 5 else n\n', encoding="utf-8")
    candidate = tmp_path / "candidate.comb"
    for compiler in ([vm], [sys.executable, "-m", "b_lang.cli"]):
        subprocess.run([*compiler, "build", provider, "--edition", edition, "--target", "comb", "-o", candidate],
                       check=True, capture_output=True, timeout=30)
        run(*build, "--library", "rates=candidate.comb", "-o", "blocked.hive", expected=1)
        run("replace-hive-library", "--expect-sha256", receipt, baseline, "--library", "rates=candidate.comb",
            "--expect-library-sha256", "rates=" + digest(candidate), "-o", "blocked.hive", expected=1)
        assert not (tmp_path / "blocked.hive").exists()
        assert digest(baseline) == receipt
        assert run("run", "--expect-sha256", receipt, baseline, data=b"other") == b"3\nother\n"
    # These empty-input cases pass for both programs. An existing Hive can
    # serve as a baseline but publication must still inspect candidate links.
    checks.write_text(json.dumps([{"stdin": "", "stdout": "3\n\n"}]), encoding="utf-8")
    archived_zip = tmp_path / "historical-zip.hive"
    with ZipFile(archived_zip, "w") as archive:
        archive.writestr("bpack.json", run("inspect", historical))
        archive.writestr("blobs/" + digest(old_comb), old_comb.read_bytes())

    def pinned(path):
        return digest(path) + "=" + path.name

    for legacy in (historical, archived_zip):
        comparison = ["check-hive-stdio", pinned(baseline), pinned(legacy), pinned(checks)]
        run(*comparison)
        run(*comparison, "--publish", "blocked.hive", expected=1)
        assert not (tmp_path / "blocked.hive").exists()
    run("check-hive-stdio", pinned(historical), pinned(baseline), pinned(checks),
        "--publish", "restored.hive")
    assert digest(tmp_path / "restored.hive") == receipt
    assert digest(historical) == original_receipt
