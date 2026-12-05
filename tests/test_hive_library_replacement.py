"""Replace a sealed pure-Bee library without original source files."""
import hashlib
import json
import subprocess
import zlib

from b_lang import native


def test_hive_replacement_reuses_sealed_invoice_examples(tmp_path):
    bvm = native.engine()

    def call(*args, expected=0, message=None):
        out = subprocess.run([bvm, *map(str, args)], cwd=tmp_path, text=True,
                             capture_output=True, timeout=30)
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
    source.write_text('print rates.levy(125)\n', encoding="utf-8")
    examples = tmp_path / "invoice-examples.json"
    examples.write_text(json.dumps({"rates.levy": [{"args": [125], "output": 250},
                                                   {"args": [-8], "output": -16}]}), encoding="utf-8")
    build = ["build", source, "--edition", "0.38", "--target", "hive", "--library", f"rates={old}"]
    call(*build, "-o", "old.hive", "--examples", examples)
    call(*build, "-o", "untested.hive")
    source.unlink()
    examples.unlink()
    (tmp_path / old).unlink()

    def receipt(file):
        return hashlib.sha256((tmp_path / file).read_bytes()).hexdigest()

    sealed = receipt("old.hive")

    def replace(candidate, old="old.hive", digest=sealed, **expect):
        return call("replace-hive-library", "--expect-sha256", digest, old, "--library",
                    f"rates={candidate}", "-o", "new.hive", **expect)

    replace(good, digest="0" * 64, expected=1, message="SHA-256 mismatch")
    replace(good, old="untested.hive", digest=receipt("untested.hive"), expected=1,
            message="no sealed examples for rates.levy")
    replace(signature, expected=1, message="E_API_SIGNATURE")
    replace(wrong, expected=1, message="expected 250, observed 375")
    assert not (tmp_path / "new.hive").exists() and receipt("old.hive") == sealed

    replace(good)
    newer = receipt("new.hive")
    assert newer != sealed
    a, b = [json.loads(zlib.decompress((tmp_path / file).read_bytes()[6:], -15))
            for file in ("old.hive", "new.hive")]
    assert a["modules"].pop("rates") != b["modules"].pop("rates")
    assert a == b  # Client, edition, examples and any other libraries are unchanged.
    replace(wrong, expected=1, message="output must be a new path")
    assert receipt("new.hive") == newer and receipt("old.hive") == sealed
    for candidate in (good, wrong, signature):
        (tmp_path / candidate).unlink()
    assert call("run", "--expect-sha256", sealed, "old.hive") == "250\n"
    assert call("run", "--expect-sha256", newer, "new.hive") == "250\n"
