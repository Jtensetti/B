"""Preview source modules check quantities before erasing them to SI numbers."""
import hashlib
from pathlib import Path
import subprocess

import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


SCALE = Path(__file__).with_name("native_fixtures") / "preview_scaled_module.bee"


@pytest.mark.parametrize("edition", ["0.37", "0.38"])
def test_frozen_scaled_module_keeps_the_historical_disagreement(frontends, edition):
    # These readers already disagreed before Preview. Do not reinterpret
    # either archived source edition when changing the Preview checker.
    reference, standalone = frontends
    old = invoke(reference, SCALE, "check", edition)
    assert old.returncode and "E_UNIT: Unknown unit 'pair'" in old.stderr, old
    native = invoke(standalone, SCALE, "check", edition)
    assert native.returncode == 0, native


def test_preview_scaled_module_preserves_checked_dimensions(tmp_path, frontends):
    model, source = tmp_path / "scale.bee", tmp_path / "invoice.bee"
    model.write_bytes(SCALE.read_bytes())
    source.write_text('import "./scale.bee" as s\n'
                      'print s.mass(3) as g\nprint s.mass(3) as parcel\nprint s.fee(5 kg)\nprint s.fee(s.mass(3))\n')
    expected = "12000.0\n6.0\n4\n8\n"
    builds = []
    for i, cli in enumerate(frontends):
        run = invoke(cli, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
        archive = tmp_path / f"invoice-{i}.hive"
        built = invoke(cli, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert not built.returncode, built
        builds.append((archive, hashlib.sha256(archive.read_bytes()).hexdigest()))
    model.unlink()
    source.unlink()
    for archive, pin in builds:
        result = subprocess.run([*frontends[1], "run", "--expect-sha256", pin, archive], text=True,
                                capture_output=True, timeout=30, cwd=tmp_path)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


@pytest.mark.parametrize("expr", ["s.fee(5)", "s.fee(5 m)", "s.mass(1)", "s.mass(1) as m"])
def test_preview_checked_module_does_not_accept_erased_floats(tmp_path, frontends, expr):
    model, source = tmp_path / "scale.bee", tmp_path / "invoice.bee"
    model.write_text("fn mass(n: Int) -> Mass = n * 2 kg\nfn fee(x: Mass) -> Int = if x > 5 kg then 8 else 4\n")
    source.write_text(f'import "./scale.bee" as s\nprint {expr}\n')
    archive = tmp_path / "failed.hive"
    for cli in frontends:
        rejected = invoke(cli, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert rejected.returncode and ("E_TYPE" in rejected.stderr or "E_UNIT" in rejected.stderr), rejected
        assert not archive.exists()


def test_preview_derived_scales_reject_zero_and_conflicting_imports(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    (tmp_path / "a.bee").write_bytes(SCALE.read_bytes())
    for factor in (0, 3):
        first = 'import "./a.bee" as a\n' if factor else ""
        source.write_text(first + 'import "./b.bee" as b\nprint b.mass(1) as kg\n')
        (tmp_path / "b.bee").write_text(SCALE.read_text().replace("2 kg", f"{factor} kg"))
        for cli in frontends:
            rejected = invoke(cli, source, "check")
            assert rejected.returncode and "E_UNIT" in rejected.stderr, rejected


def reject_unit(frontends, source, code):
    output = source.with_suffix(".hive")
    output.write_bytes(b"approved")
    for cli in frontends:
        result = invoke(cli, source, "build", PREVIEW, "--target", "hive", "-o", output)
        assert result.returncode == 1 and code in result.stderr, result
        assert output.read_bytes() == b"approved"


@pytest.mark.parametrize("first", ["unit", "currency"])
@pytest.mark.parametrize("second", ["unit", "currency"])
def test_preview_rejects_repeated_tags(tmp_path, frontends, first, second):
    source = tmp_path / "duplicate.bee"
    source.write_text(f"{first} Ticket\n{second} Ticket\n", encoding="utf-8")
    reject_unit(frontends, source, "E_UNIT:" if second == "unit" else "E_CURRENCY:")


@pytest.mark.parametrize(("declaration", "code"), [
    ("parcel, parcel", "E_UNIT:"),
    ("parcel = 2 kg\nunit parcel = 2 kg", "E_UNIT:"),
    ("degC = 1 K", "E_UNIT:"),
    ("codepoints", "E_UNIT:"),
    ("Tick\nrecord Tick { n: Int }", "E_NAME:"),
    ("Tick\nenum Tick { Tock }", "E_NAME:"),
    ("parcel\nprint 1 parcel as parcel", "E_UNIT:"),
    ("parcel\nprint 1 m per parcel as m per parcel", "E_UNIT:"),
])
def test_preview_rejects_conflicting_declarations(tmp_path, frontends, declaration, code):
    source = tmp_path / "units.bee"
    source.write_text(f"unit {declaration}\n", encoding="utf-8")
    reject_unit(frontends, source, code)


@pytest.mark.parametrize(("declaration", "code"), [
    ("Token = 2 kg", "E_SYNTAX:"),
    ("Token\nunit small = 0.1 Token", "E_CURRENCY:"),
])
def test_preview_disallows_fixed_scales_on_currency_tags(tmp_path, frontends, declaration, code):
    source = tmp_path / "money.bee"
    source.write_text(f"currency {declaration}\n", encoding="utf-8")
    reject_unit(frontends, source, code)


@pytest.mark.parametrize("sibling", [False, True])
def test_preview_module_cannot_capture_an_ambient_scale(tmp_path, frontends, sibling):
    source = tmp_path / "app.bee"
    scale = SCALE.read_text(encoding="utf-8")
    if sibling:
        (tmp_path / "earlier.bee").write_text(scale, encoding="utf-8")
        scale = 'import "./earlier.bee" as earlier\n'
    model = tmp_path / "model.bee"
    model.write_text("fn weigh() -> Mass = 2 pair\n", encoding="utf-8")
    source.write_text(scale + 'import "./model.bee" as model\nprint model.weigh() as kg\n', encoding="utf-8")
    for cli in frontends:
        rejected = invoke(cli, source, "check")
        assert rejected.returncode == 1 and "pair" in rejected.stderr, rejected


def test_preview_same_scale_in_independent_imports(tmp_path, frontends):
    source = tmp_path / "app.bee"
    for alias in ("a", "b"):
        (tmp_path / f"{alias}.bee").write_bytes(SCALE.read_bytes())
    source.write_text('import "./a.bee" as a\nimport "./b.bee" as b\n'
                      'print (a.mass(1) + b.mass(1)) as kg\n', encoding="utf-8")
    for cli in frontends:
        result = invoke(cli, source, "run")
        assert (result.returncode, result.stdout, result.stderr) == (0, "8.0\n", ""), result


@pytest.mark.parametrize(("first", "second"), [
    ("Mass", "Length"), ("Mass", "Float"), ("Float", "Mass"),
    ("Money[SEK]", "Money[EUR]"), ("Dict[Text, Mass]", "Text"),
])
def test_preview_quantity_fields_have_a_single_dimension_per_module(tmp_path, frontends, first, second):
    source = tmp_path / "fields.bee"
    source.write_text(f"record A {{ amount: {first} }}\nrecord B {{ amount: {second} }}\n",
                      encoding="utf-8")
    reject_unit(frontends, source, "E_UNIT:")


@pytest.mark.parametrize(("annotation", "expression"), [
    ("Mass", "0"), ("Mass", "0.0"), ("Any", "1 kg"), ("Dict[Text, Mass]", "{}"),
])
def test_preview_explicit_bindings_cannot_erase_or_introduce_a_dimension(tmp_path, frontends, annotation, expression):
    source = tmp_path / "bindings.bee"
    for context in ("let x: {} = {}", "fn f() -> Int = let x: {} = {} in 1"):
        source.write_text(context.format(annotation, expression) + "\n", encoding="utf-8")
        reject_unit(frontends, source, "E_UNIT:")


def test_preview_record_field_aliases_and_independent_modules(tmp_path, frontends):
    for alias, dimensions in (("mass", ("Mass", "Massa")), ("length", ("Length", "Längd"))):
        (tmp_path / f"{alias}.bee").write_text(
            f"record A {{ size: {dimensions[0]} }}\nrecord B {{ size: {dimensions[1]} }}\n",
            encoding="utf-8")
    source = tmp_path / "report.bee"
    source.write_text('import "./mass.bee" as mass\nimport "./length.bee" as length\n'
                      'fn baseline() -> Mass = 0\nlet x: Mass = 0 kg\nprint (baseline() + x) as kg\n',
                      encoding="utf-8")
    for cli in frontends:
        run = invoke(cli, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, "0.0\n", ""), run


@pytest.mark.parametrize(("program", "code"), [
    ("unit m, km\nprint untag((1 as km) to m)", "E_UNIT:"),
    ("unit first = 2 kg\nunit second = 3 g\nprint untag((1 as first) to second)", "E_UNIT:"),
    ("currency SEK\nprint untag((1 as SEK) to SEK)", "E_CURRENCY:"),
])
def test_preview_scalar_conversion_requires_a_shared_declared_root(tmp_path, frontends, program, code):
    source = tmp_path / "convert.bee"
    source.write_text(program + "\n", encoding="utf-8")
    reject_unit(frontends, source, code)


def test_preview_tag_conversions_keep_physical_names_and_float_results(tmp_path, frontends):
    source = tmp_path / "convert.bee"
    source.write_text(
        "unit token\nunit bar = 2 token\nunit m\nunit km = 1000 m\n"
        "unit pack = 0.1 kg\nunit item = 0.2 pack\n"
        "print untag((1 as bar) to token)\nprint 1 bar as Pa\n"
        "print untag((1 as m) to m)\nprint untag((1 as km) to m)\n"
        "print untag((1 as item) to pack)\n", encoding="utf-8")
    for cli in frontends:
        run = invoke(cli, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, "2.0\n100000.0\n1.0\n1000.0\n0.2\n", ""), run


def test_js_untag_keeps_numeric_kind_after_conversion_and_selection(tmp_path, frontends):
    from shutil import which
    node = which("node")
    if not node:
        pytest.skip("install Node to run the two JS exports")
    source = tmp_path / "scalars.bee"
    source.write_text(
        "unit base\nunit box = 2 base\n"
        "let qty = 3 as box\nlet converted = untag(qty to base)\n"
        "print untag(qty)\nprint converted\nprint untag((1 as box) to base)\n"
        "let chosen = keep_between(3, 0, 10.0)\n"
        "print untag(chosen)\nprint untag(keep_between(30, 0, 10.0))\n",
        encoding="utf-8")
    expected = "3\n6.0\n2.0\n3\n10.0\n"
    for cli in frontends:
        run = invoke(cli, source, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
    for target in ("js", "js-exact"):
        dest = tmp_path / (target + ".cjs")
        built = invoke(frontends[0], source, "build", PREVIEW, "--target", target, "-o", dest)
        assert not built.returncode, built
        run = subprocess.run([node, dest], capture_output=True, text=True, timeout=30)
        assert (run.returncode, run.stdout, run.stderr) == (0, expected, ""), run
