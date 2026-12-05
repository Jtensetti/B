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

    call(*prefix, "--library", "shipping=shipping_new.comb", "-o", "new.hive")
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
