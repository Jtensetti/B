"""Preview total consumes typed comprehensions in input order without two lists."""
import json
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_sum_preserves_big_int_order_and_empty_ranges(tmp_path, frontends):
    source = tmp_path / "ledger.bee"
    source.write_text(
        "print total([as_integer(next_line()) for i in steps(4) where i != 1])\n"
        "print next_line()\n"
        "print total([i for i in steps(0)])\n"
        "print total([i for i in steps(-2)])\n"
        "print total([i for i in [9007199254740993, -9007199254740992, 17]])\n",
        encoding="utf-8",
    )
    inputs = "9223372036854775808\n-9223372036854775809\n10\nleft intact\n"
    expected = "9\nleft intact\n0\n0\n18\n"
    reference, engine = frontends
    artifacts = []
    for cmd in (reference, engine):
        ran = subprocess.run([*cmd, "run", source, "--edition", PREVIEW], input=inputs,
                             text=True, capture_output=True, timeout=30)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, expected, ""), ran
        archive = tmp_path / f"ledger-{len(artifacts)}.hive"
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 0, built
        artifacts.append(archive)
    source.unlink()
    for archive in artifacts:
        ran = subprocess.run([*engine, "run", archive], input=inputs, text=True,
                             capture_output=True, timeout=30)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, expected, ""), ran


def test_preview_sum_falls_back_to_ordinary_float_or_type_error(tmp_path, frontends):
    # An external Comb annotation alone is not evidence that an item is integer.
    _, engine = frontends
    program = tmp_path / "ledger.bee"
    binary = tmp_path / "ledger.comb"
    program.write_text("print total([1 for i in steps(3)])\n", encoding="utf-8")
    built = invoke(engine, program, "build", PREVIEW, "--target", "comb", "-o", binary)
    assert built.returncode == 0, built
    doc = json.loads(binary.read_bytes())
    node = doc["statements"][0]["expression"]["operands"][0]["operands"][1]
    for value, expected in [(0.25, "0.75\n"), ("not numeric", None)]:
        node["value"] = value
        modified = tmp_path / ("float.comb" if expected else "bad.comb")
        modified.write_text(json.dumps(doc), encoding="utf-8")
        run = subprocess.run([*engine, "run", modified], text=True, capture_output=True, timeout=30)
        if expected is not None:
            assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
        else:
            assert run.returncode and not run.stdout and "number" in run.stderr.lower(), run


def test_preview_decimal_input_keeps_big_int_fallback(tmp_path, frontends):
    source = tmp_path / "parcel.bee"
    source.write_text("print as_integer(next_line())\n", encoding="utf-8")
    values = [
        ("+0007", "7"), ("-0", "0"), ("\u20039223372036854775807\u00a0", "9223372036854775807"),
        ("-9223372036854775808", "-9223372036854775808"),
        ("9223372036854775808", "9223372036854775808"),
        ("-9223372036854775809", "-9223372036854775809"),
        ("18446744073709551616000", "18446744073709551616000"),
    ]

    def check(cmd):
        for wire, expected in values:
            ran = subprocess.run(cmd, input=wire + "\n", text=True, encoding="utf-8",
                                 capture_output=True, timeout=30)
            assert (ran.returncode, ran.stdout, ran.stderr) == (0, expected + "\n", ""), ran
        for wire in ("", "0x10", "1_000", "1e9", "--7"):
            ran = subprocess.run(cmd, input=wire + "\n", text=True, encoding="utf-8",
                                 capture_output=True, timeout=30)
            assert ran.returncode and not ran.stdout and "invalid int" in ran.stderr.lower(), ran

    for command in frontends:
        check([*command, "run", source, "--edition", PREVIEW])
    _, engine = frontends
    archive = tmp_path / "parcel.hive"
    built = invoke(engine, source, "build", PREVIEW, "--target", "hive", "-o", archive)
    assert built.returncode == 0, built
    source.unlink()
    check([*engine, "run", archive])
