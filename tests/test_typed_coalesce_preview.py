"""Both preview compilers check a dynamic fallback when and only when it is used."""
import json
import os
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_typed_fallback_keeps_record_fields_and_is_lazy(tmp_path, frontends):
    source = tmp_path / "invoice.bee"
    source.write_text(r'''
record Invoice { number: Int, note: Option[Text] }
fn load(previous: Option[Invoice], packet: Text) -> Invoice = previous ?? read_json(packet)
print write_typed_json(load(none, "{\"number\":9007199254740993}"))
print write_typed_json(load(Invoice(number: 7, note: none), "not JSON"))
let missing: Option[Int] = none
let optional_fallback: Option[Int] = read_json("null")
print write_typed_json(missing ?? optional_fallback)
let dynamic: Option[Any] = none
print dynamic ?? read_json("null")
''', encoding="utf-8")
    expected = (
        '{"number": 9007199254740993, "note": null}\n'
        '{"number": 7, "note": null}\n'
        'null\nNone\n'
    )
    archives = []
    for i, frontend in enumerate(frontends):
        result = invoke(frontend, source, "run")
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        archive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode and "needs one input and a target type" in frozen.stderr, frozen
    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        result = subprocess.run([*frontends[1], "run", archive], cwd=tmp_path, env=clean,
                                capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result


def test_preview_typed_dynamic_fallback_rejects_null_or_bad_fields(tmp_path, frontends):
    source = tmp_path / "bad.bee"
    cases = (
        'let value: Option[Int] = none\nprint value ?? read_json("null")\n',
        'record Invoice { number: Int }\n'
        'let value: Option[Invoice] = none\n'
        'print write_typed_json(value ?? read_json(' + json.dumps('{"number":"bad"}') + '))\n',
    )
    for code in cases:
        source.write_text(code, encoding="utf-8")
        for frontend in frontends:
            result = invoke(frontend, source, "run")
            assert result.returncode and not result.stdout and "expected int" in result.stderr.lower(), result


def test_preview_coalesce_preserves_collection_shape_until_a_typed_use(tmp_path, frontends):
    source = tmp_path / "invoice-fallback.bee"
    report = r'''
let received: Option[Dict[Text, List[Int]]] = read_json(read_input())
let empty: Option[Dict[Text, List[Text]]] = none
let review = received ?? empty ?? {"row": ["unposted"]}
'''
    display = 'print write_typed_json(review)\n'
    strict = 'let payable: Dict[Text, List[Int]] = review\nprint write_typed_json(payable)\n'
    cases = (('{"row":[9007199254740993]}', '{"row": [9007199254740993]}\n'),
             ("null", '{"row": ["unposted"]}\n'))

    def assert_outputs(command, payment, **kwargs):
        for input_text, expected in cases:
            result = subprocess.run(command, input=input_text, capture_output=True, text=True, timeout=30, **kwargs)
            if payment and input_text == "null":
                assert result.returncode and not result.stdout and "expected int" in result.stderr.lower(), result
            else:
                assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    archives = []
    for i, frontend in enumerate(frontends):
        for payment, tail in ((False, display), (True, strict)):
            source.write_text(report + tail, encoding="utf-8")
            assert_outputs([*frontend, "run", source, "--edition", PREVIEW], payment)
            archive = tmp_path / f"invoice-{i}-{payment}.hive"
            sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
            assert sealed.returncode == 0, sealed
            archives.append((archive, payment))
        source.write_text('let missing: Option[Int] = none\nprint missing ?? "unposted"\n', encoding="utf-8")
        refused = invoke(frontend, source, "check")
        assert refused.returncode and "incompatible" in refused.stderr.lower(), refused
    source.write_text(report + display, encoding="utf-8")
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode and "incompatible" in frozen.stderr.lower(), frozen

    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive, payment in archives:
        assert_outputs([*frontends[1], "run", archive], payment, cwd=tmp_path, env=clean)


def test_preview_preserves_known_element_types_for_empty_defaults(tmp_path, frontends):
    source = tmp_path / "empty-defaults.bee"
    source.write_text(
        "record Previous { posted: Option[List[Int]], adjustments: Option[Dict[Text, Int]] }\n"
        "let previous: Previous = read_json(read_input())\n"
        "print total(previous.posted ?? [])\n"
        "print total(contents(previous.adjustments ?? {}))\n",
        encoding="utf-8",
    )
    cases = (
        ('{"posted":null,"adjustments":null}', "0\n0\n"),
        ('{"posted":[9007199254740993,17],"adjustments":{"approved":23}}', "9007199254741010\n23\n"),
    )

    def assert_totals(command, **kwargs):
        for wire, expected in cases:
            result = subprocess.run(command, input=wire, capture_output=True, text=True, timeout=30, **kwargs)
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    archives = []
    for i, frontend in enumerate(frontends):
        assert_totals([*frontend, "run", source, "--edition", PREVIEW])
        archive = tmp_path / f"previous-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        assert_totals([*frontends[1], "run", archive], cwd=tmp_path, env=clean)


def test_preview_dynamic_record_key_keeps_payment_boundary(tmp_path, frontends):
    source = tmp_path / "report.bee"
    report = ('let report = record { amount = 9007199254740993, status = "unposted" }\n'
              'let key: Any = read_json(read_input())\n')
    cases = (('"amount"', "9007199254740993\n", "9007199254740993\n"),
             ('"status"', "unposted\n", None),
             ('"missing"', "0\n", "0\n"),
             ('null', None, None))

    def verify(command, payment, **kwargs):
        for wire, shown, approved in cases:
            result = subprocess.run(command, input=wire, capture_output=True, text=True, timeout=30, **kwargs)
            expected = approved if payment else shown
            if expected is None:
                error = "expected text" if wire == "null" else "expected int"
                assert result.returncode and not result.stdout and error in result.stderr.lower(), result
            else:
                assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result

    archives = []
    for i, frontend in enumerate(frontends):
        for payment, tail in ((False, "print report[key] ?? 0\n"),
                              (True, "let payable: Int = report[key] ?? 0\nprint payable\n")):
            source.write_text(report + tail, encoding="utf-8")
            verify([*frontend, "run", source, "--edition", PREVIEW], payment)
            archive = tmp_path / f"report-{i}-{payment}.hive"
            built = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
            assert built.returncode == 0, built
            archives.append((archive, payment))
        source.write_text(report.split("let key:")[0] + 'print write_typed_json(report["amount"] ?? 0)\n')
        known = invoke(frontend, source, "run")
        assert (known.returncode, known.stdout, known.stderr) == (0, "9007199254740993\n", ""), known
    source.write_text(report.split("let key:")[0] + 'let key: Text = "status"\nprint report[key]\n')
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode and "incompatible" in frozen.stderr.lower(), frozen

    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive, payment in archives:
        verify([*frontends[1], "run", archive], payment, cwd=tmp_path, env=clean)
