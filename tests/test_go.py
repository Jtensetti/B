"""Go as a relative: signatures read with go/types, calls across a JSON-lines border."""
import io
import shutil
from contextlib import redirect_stdout

import pytest

from b_lang.compiler import compile_b
from b_lang.runtime import ForeignError
from b_lang.types import BError

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="Go toolchain not installed")

GEO = '''package geo

import "errors"

func Scale(xs []float64, k float64) []float64 {
	out := make([]float64, len(xs))
	for i, x := range xs {
		out[i] = x * k
	}
	return out
}

func Zone(prefix string) (int, error) {
	if prefix == "1" {
		return 1, nil
	}
	return 0, errors.New("no zone for " + prefix)
}

func Count(words map[string]int) int {
	n := 0
	for _, v := range words {
		n += v
	}
	return n
}

type Point struct{ X float64 }

func Origin() Point { return Point{} }
'''


@pytest.fixture
def geo(tmp_path, monkeypatch):
    folder = tmp_path / "geo"
    folder.mkdir()
    (folder / "go.mod").write_text("module example.com/geo\n\ngo 1.22\n")
    (folder / "geo.go").write_text(GEO)
    monkeypatch.setenv("B_PROGRAM_DIR", str(tmp_path))


def run(source):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        exec(compile_b(source, strict=True).code, {"__name__": "__b_test__"})
    return buffer.getvalue().splitlines()


def test_the_standard_library_is_typed_from_go_metadata():
    assert run('use go:"strings" as s\nprint s.Repeat("ab", 3)\nprint to_json(s.Split("a,b", ","))\n'
               'let n: Int = s.Count("cheese", "e")\nprint n\n') == ["ababab", '["a", "b"]', "3"]


def test_go_result_text_is_lossless_before_json_encoding(tmp_path, monkeypatch):
    """Invalid byte strings must not turn into U+FFFD or collide as JSON keys."""
    library = tmp_path / "octets"
    library.mkdir()
    (library / "go.mod").write_text("module b.test/octets\n\ngo 1.22\n", encoding="utf-8")
    (library / "octets.go").write_text(r'''package octets

func Nested() [1]map[string][]string {
    return [1]map[string][]string{{"x": {"good", "\xff"}}}
}
func Keys(valid bool) map[string][]byte {
    if valid { return map[string][]byte{"\ufffd": {255}} }
    return map[string][]byte{"\ufffd": {1}, "\xff": {2}}
}
func Optional(has bool) *string {
    s := "\xff"
    if has { return &s }
    return nil
}
func Fail() (string, error) { return "\xff", nil }
''', encoding="utf-8")
    monkeypatch.setenv("B_PROGRAM_DIR", str(tmp_path))
    imports = 'use go:"./octets" as octets\n'
    for call in ("Nested()", "Keys(false)", "Optional(true)", "Fail()"):
        with pytest.raises(ForeignError, match="contains invalid UTF-8"):
            run(imports + f"print octets.{call}\n")
    assert run(imports + 'print octets.Optional(false) ?? "nil"\nprint to_json(octets.Keys(true))\n') == [
        "nil", '{"\ufffd": [255]}']


def test_query_unescape_rejects_bad_utf8_only_in_preview(tmp_path):
    import subprocess
    import sys

    source = tmp_path / "query.bee"
    source.write_text('use go:"net/url" as url\n'
                      'foreign url.QueryUnescape(Text) -> Option[Text] on error\n'
                      'print url.QueryUnescape("%FF") ?? "invalid"\n'
                      'print url.QueryUnescape("%EF%BF%BD") ?? "invalid"\n', encoding="utf-8")
    for edition, expected in (("0.38", "\ufffd\n\ufffd\n"), ("0.39-preview", "invalid\n\ufffd\n")):
        result = subprocess.run([sys.executable, "-m", "b_lang.cli", "run", source, "--strict", "--edition", edition],
                                capture_output=True, timeout=120)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected.encode(), b""), result


def test_a_local_module_with_lists_maps_and_units(geo):
    assert run('use go:"./geo" as geo\n'
               'print to_json(geo.Scale([1.0, 2.5], 2.0))\n'
               'print geo.Count({"a": 2, "b": 3})\n') == ["[2.0, 5.0]", "5"]


def test_a_go_error_becomes_none_when_declared(geo):
    assert run('use go:"./geo" as geo\nforeign geo.Zone(Text) -> Option[Int] on error\n'
               'print to_json([geo.Zone(p) ?? 0 for p in ["1", "7"]])\n') == ["[1, 0]"]
    with pytest.raises(ForeignError):
        run('use go:"./geo" as geo\nprint geo.Zone("7")\n')


@pytest.mark.parametrize(("source", "fragment"), [
    ('use go:"strings" as s\nlet x: Int = s.Repeat("a", 2)\n', "expected Int, got Text"),
    ('use go:"strings" as s\nprint s.Repeat(2, "a")\n', "argument 1"),
    ('use go:"./geo" as geo\nprint geo.Origin()\n', "not a function B can type"),
    ('use go:"./geo" as geo\nforeign geo.Zone(Text) -> Option[Int] on KeyError\n', "is caught as 'on error'"),
])
def test_mistakes_at_the_go_border_are_compile_errors(geo, source, fragment):
    with pytest.raises(BError) as exc:
        compile_b(source, strict=True)
    assert fragment in exc.value.message


def test_rechecks_a_changed_signature_in_the_same_process(geo, tmp_path):
    source = 'use go:"./geo" as geo\nprint geo.Zone("1")\n'
    compile_b(source, strict=True)
    provider = tmp_path / "geo" / "geo.go"
    provider.write_text(GEO.replace("Zone(prefix string)", "Zone(prefix string, local bool)"))
    with pytest.raises(BError, match="argument"):
        compile_b(source, strict=True)
    compile_b(source.replace('Zone("1")', 'Zone("1", true)'), strict=True)


@pytest.mark.parametrize("route", ["hosted", "hive"])
def test_preview_go_named_byte_slice_results(tmp_path, route):
    import ipaddress
    import os
    from pathlib import Path
    import subprocess
    import sys

    from b_lang import native

    project = tmp_path / "source"
    project.mkdir()
    client = project / "app.bee"
    import_ = 'use go:"net" as network\n'
    client.write_text(
        import_ + 'let ipv4: List[Int] = network.IPv4(192, 0, 2, 255)\n'
        'let ipv6: List[Int] = network.ParseIP("2001:db8::ff")\n'
        'print write_typed_json(ipv4)\nprint write_typed_json(ipv6)\n',
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    cli = [sys.executable, "-m", "b_lang.cli"]
    common = [str(client), "--strict", "--edition", "0.39-preview"]
    expected = "\n".join(str(list(ipaddress.IPv6Address(address).packed))
                         for address in ("::ffff:192.0.2.255", "2001:db8::ff")) + "\n"
    if route == "hosted":
        old = subprocess.run([*cli, "check", str(client), "--strict", "--edition", "0.38"], cwd=tmp_path,
                             env=env, capture_output=True, text=True, timeout=120)
        assert old.returncode and "not a function" in old.stderr, old.stderr
        result = subprocess.run([*cli, "run", *common], cwd=tmp_path, env=env, capture_output=True,
                                text=True, timeout=180)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        bad = project / "bad.bee"
        bad.write_text(import_ + 'print network.IPv4(256, 0, 2, 255)\n', encoding="utf-8")
        outrange = subprocess.run([*cli, "run", str(bad), "--strict", "--edition", "0.39-preview"],
                                  cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
        assert outrange.returncode and not outrange.stdout and "uint8" in outrange.stderr, outrange
        return
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "network.hive"
    subprocess.run([*cli, "build", *common, "--target", "hive", "-o", hive], cwd=tmp_path,
                   env=env, check=True, timeout=180)
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    recipient = {**({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
                 "PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    replay = subprocess.run([engine, "run", hive], cwd=tmp_path, env=recipient, capture_output=True,
                            text=True, timeout=60)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


@pytest.mark.parametrize("route", ["hosted", "hive"])
def test_preview_go_named_byte_slice_arguments(tmp_path, route):
    import os
    from pathlib import Path
    import subprocess
    import sys

    from b_lang import native

    project = tmp_path / "source"
    provider = project / "network"
    provider.mkdir(parents=True)
    (provider / "go.mod").write_text("module example.org/network\ngo 1.24\n", encoding="utf-8")
    (provider / "network.go").write_text(
        'package network\nimport "net"\n'
        'func Display(address net.IP) string { return address.String() }\n'
        'type Label string\n'
        'func Show(label Label) string { return string(label) }\n',
        encoding="utf-8",
    )
    client = project / "app.bee"
    import_ = 'use go:"./network" as network\n'
    values = "use go:\"net\" as addresses\n"
    client.write_text(
        import_ + values + "print network.Display([192, 0, 2, 255])\n"
        'print network.Display(addresses.ParseIP("2001:db8::ff"))\n',
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    cli = [sys.executable, "-m", "b_lang.cli"]
    args = [str(client), "--strict", "--edition", "0.39-preview"]
    expected = "192.0.2.255\n2001:db8::ff\n"
    if route == "hosted":
        result = subprocess.run([*cli, "run", *args], cwd=tmp_path, env=env, capture_output=True,
                                text=True, timeout=180)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, ""), result
        for expr, diagnostic in (("network.Display([256])", "uint8"), ('network.Show("other")', "not a function")):
            client.write_text(import_ + f"print {expr}\n", encoding="utf-8")
            wrong = subprocess.run([*cli, "run", *args], cwd=tmp_path, env=env, capture_output=True,
                                   text=True, timeout=180)
            assert wrong.returncode and not wrong.stdout and diagnostic in wrong.stderr, wrong
        return
    pytest.importorskip("PyInstaller")
    hive = tmp_path / "network.hive"
    subprocess.run([*cli, "build", *args, "--target", "hive", "-o", hive], cwd=tmp_path,
                   env=env, check=True, timeout=180)
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    recipient = {**({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
                 "PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    replay = subprocess.run([engine, "run", hive], cwd=tmp_path, env=recipient, capture_output=True,
                            text=True, timeout=60)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


@pytest.mark.parametrize("with_replacement", [False, True])
def test_preview_go_local_module_inputs_are_rechecked_and_sealed(tmp_path, with_replacement):
    import os
    from pathlib import Path
    import subprocess
    import sys

    from b_lang import native

    pytest.importorskip("PyInstaller")
    project = tmp_path / "source"
    provider = project / "Label"
    support = project / "Support"
    provider.mkdir(parents=True)
    module = provider / "go.mod"
    binding = 'func Label(s string) string { return prefix + s }\n'
    embedded = 'import _ "embed"\n//go:embed prefix.txt\nvar prefix string\n'
    if with_replacement:
        support.mkdir()
        module.write_text(
            "module example.org/label\n\ngo 1.22\n"
            'require example.org/support v1.2.3\n'
            'replace example.org/support v1.2.3 => "../Support"\n',
            encoding="utf-8",
        )
        (support / "go.mod").write_text("module example.org/support\n\ngo 1.22\n", encoding="utf-8")
        (provider / "label.go").write_text(
            'package label\nimport "example.org/support"\n'
            'func Label(s string) string { return support.Tag(s) }\n',
            encoding="utf-8",
        )
        (support / "support.go").write_text(
            'package support\n' + embedded + 'func Tag(s string) string { return prefix + s }\n',
            encoding="utf-8",
        )
    else:
        module.write_text("module example.org/label\n\ngo 1.22\n", encoding="utf-8")
        (provider / "label.go").write_text("package label\n" + embedded + binding, encoding="utf-8")
    dependency = (support if with_replacement else provider) / "prefix.txt"
    dependency.write_text("before:", encoding="utf-8")
    source = project / "app.bee"
    source.write_text('use go:"./Label" as label\nprint label.Label("test")\n', encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
           "B_CACHE_DIR": str(tmp_path / "shared-build")}
    cli = [sys.executable, "-m", "b_lang.cli"]
    common = [str(source), "--strict", "--edition", "0.39-preview"]
    outputs = {}
    original = module.read_bytes()
    for version in ("before", "after"):
        if version == "after":
            dependency.write_text(dependency.read_text(encoding="utf-8").replace("before:", "after:"), encoding="utf-8")
        run = subprocess.run([*cli, "run", *common], cwd=project, env=env,
                             capture_output=True, text=True, timeout=120)
        assert (run.returncode, run.stdout, run.stderr) == (0, f"{version}:test\n", ""), run
        archive = tmp_path / f"{version}.hive"
        subprocess.run([*cli, "build", *common, "--target", "hive", "-o", archive],
                       cwd=project, env=env, check=True, timeout=240)
        outputs[archive] = version
    assert module.read_bytes() == original
    engine = Path(native.engine()).resolve()
    shutil.rmtree(project)
    shutil.rmtree(tmp_path / "shared-build")
    recipient = {**({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
                 "PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "fresh-hive")}
    for file, version in outputs.items():
        result = subprocess.run([engine, "run", file], cwd=tmp_path, env=recipient,
                                capture_output=True, text=True, timeout=60)
        assert (result.returncode, result.stdout, result.stderr) == (0, f"{version}:test\n", ""), result


@pytest.mark.parametrize("seal", [False, True], ids=["live", "hive"])
def test_go_fixed_array_result_and_exact_input_length(tmp_path, seal):
    if seal:
        pytest.importorskip("PyInstaller")
    import os
    from pathlib import Path
    import subprocess
    import sys

    provider = tmp_path / "packet"
    provider.mkdir()
    (provider / "go.mod").write_text("module example.org/packet\n\ngo 1.22\n", encoding="utf-8")
    (provider / "packet.go").write_text(
        'package packet\nimport "encoding/hex"\n'
        'func Tag(b [4]byte) string { return hex.EncodeToString(b[:]) }\n'
        'func Fold(x [2][3]int) int { return x[0][0] }\n',
        encoding="utf-8")
    source = tmp_path / "hashes.bee"
    import_ = 'use go:"crypto/sha256" as hash\nuse go:"encoding/hex" as wire\nuse go:"./packet" as packet\n'
    expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad\n00017fff\n"
    command = [sys.executable, "-m", "b_lang.cli"]

    def invoke(action, *args):
        return subprocess.run([*command, action, str(source), "--edition", "0.39-preview", *args],
                              cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
                              capture_output=True, text=True, timeout=180)

    source.write_text(import_ + 'print wire.EncodeToString(hash.Sum256(wire.DecodeString("616263")))\n'
                      'print packet.Tag([0, 1, 127, 255])\n', encoding="utf-8")
    if not seal:
        live = invoke("run", "--strict")
        assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
        for invalid in ("[0, 1, 127]", "[0, 1, 127, 255, 0]"):
            source.write_text(import_ + f"print packet.Tag({invalid})\n", encoding="utf-8")
            wrong = invoke("run", "--strict")
            assert wrong.returncode and not wrong.stdout and "needs exactly 4 elements" in wrong.stderr, wrong
        source.write_text(import_ + "print packet.Fold([[1, 2, 3], [4, 5, 6]])\n", encoding="utf-8")
        nested = invoke("check", "--strict")
        assert nested.returncode and "not a function" in nested.stderr, nested
        return
    delivery = tmp_path / "sealed.hive"
    built = invoke("build", "--strict", "--target", "hive", "-o", str(delivery))
    assert built.returncode == 0, built
    source.unlink()
    shutil.rmtree(provider)
    from b_lang import native
    closed = subprocess.run([native.engine(), "run", str(delivery)], cwd=tmp_path,
                            env={**os.environ, "PATH": "", "BPACK_CACHE": str(tmp_path / "recipient-cache")},
                            capture_output=True, text=True, timeout=120)
    assert (closed.returncode, closed.stdout, closed.stderr) == (0, expected, ""), closed


@pytest.mark.parametrize("seal", [False, True], ids=["live", "hive"])
def test_go_unicode_runes_are_typed_and_sealed(tmp_path, seal):
    import os
    from pathlib import Path
    import subprocess
    import sys

    if seal:
        pytest.importorskip("PyInstaller")
    source = tmp_path / "unicode.bee"
    imports = 'use go:"bytes" as raw\nuse go:"unicode" as u\nuse go:"strconv" as s\n'
    source.write_text(
        imports
        + 'let upper: List[Int] = [u.ToUpper(r) for r in raw.Runes([195, 165, 206, 178, 240, 144, 144, 168])]\n'
        + 'let invalid: List[Int] = raw.Runes([255])\n'
        + 'print s.FormatBool(u.IsLetter(229))\nprint s.FormatBool(u.IsLetter(128029))\n'
        + 'print upper[0]\nprint upper[1]\nprint upper[2]\nprint invalid[0]\n',
        encoding="utf-8",
    )
    expected = "true\nfalse\n197\n914\n66560\n65533\n"
    command = [sys.executable, "-m", "b_lang.cli"]

    def invoke(action, *args):
        return subprocess.run(
            [*command, action, str(source), "--strict", "--edition", "0.39-preview", *args],
            cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            capture_output=True, text=True, timeout=180,
        )

    if not seal:
        live = invoke("run")
        assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
        source.write_text(imports + 'print u.ToUpper("a")\n', encoding="utf-8")
        wrong_type = invoke("check")
        assert wrong_type.returncode and "expected Int" in wrong_type.stderr, wrong_type
        source.write_text(imports + 'print u.ToUpper(2147483648)\n', encoding="utf-8")
        out_of_range = invoke("run")
        assert out_of_range.returncode and not out_of_range.stdout and "int32" in out_of_range.stderr, out_of_range
        return

    from b_lang import native

    delivery = tmp_path / "unicode.hive"
    built = invoke("build", "--target", "hive", "-o", str(delivery))
    assert built.returncode == 0, built
    source.unlink()
    replay = subprocess.run(
        [native.engine(), "run", str(delivery)], cwd=tmp_path,
        env={**os.environ, "PATH": "", "BPACK_CACHE": str(tmp_path / "recipient-cache")},
        capture_output=True, text=True, timeout=120,
    )
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


def test_preview_go_optional_scalars_in_standard_and_local_packages(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    from b_lang import native

    pytest.importorskip("PyInstaller")
    library = tmp_path / "options"
    library.mkdir()
    (library / "go.mod").write_text("module local/options\n\ngo 1.22\n")
    (library / "options.go").write_text("""package options

func Label(label *string) *string { return label }
func Enabled(enabled *bool) *bool { return enabled }
func Values(input map[string]*int64) []*int64 {
    return []*int64{input["missing"], input["zero"], input["big"]}
}
func Limit(limit *uint8) *uint8 { return limit }

type Internal struct { Missing bool }
func UnsupportedKey(value *Internal) bool { return value != nil }
""")
    source = tmp_path / "optional.bee"
    imports = 'use go:"flag" as flags\nuse go:"./options" as options\n'
    app = imports + '''let maximum: Option[Int] = flags.Uint64("inventory", 18446744073709551615, "inventory")
let labels: List[Option[Text]] = [options.Label(none), options.Label(""), options.Label("Malmö")]
let enabled: List[Option[Bool]] = [options.Enabled(none), options.Enabled(false), options.Enabled(true)]
let measured: List[Option[Int]] = options.Values({"zero": 0, "big": 9007199254740993})
print maximum ?? 0
print write_typed_json(labels)
print write_typed_json(enabled)
print write_typed_json(measured)
'''
    expected = '18446744073709551615\n[null, "", "Malmö"]\n[null, false, true]\n[null, 0, 9007199254740993]\n'
    cli = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def invoke(action, edition, *args):
        return subprocess.run([*cli, action, source, "--strict", "--edition", edition, *args],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=180)

    source.write_text(app, encoding="utf-8")
    live = invoke("run", "0.39-preview")
    assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
    old = invoke("check", "0.38")
    assert old.returncode, old
    source.write_text(imports + "print options.Label(12) ?? \"unknown\"\n", encoding="utf-8")
    wrong = invoke("check", "0.39-preview")
    assert wrong.returncode and "Option[Text]" in wrong.stderr, wrong
    source.write_text(imports + 'print options.UnsupportedKey(none)\n', encoding="utf-8")
    unsupported = invoke("check", "0.39-preview")
    assert unsupported.returncode and "UnsupportedKey" in unsupported.stderr, unsupported
    source.write_text(imports + 'print options.Limit(256) ?? 0\n', encoding="utf-8")
    range_error = invoke("run", "0.39-preview")
    assert range_error.returncode and not range_error.stdout and "uint8" in range_error.stderr, range_error

    source.write_text(app, encoding="utf-8")
    archive = tmp_path / "optional.hive"
    sealed = invoke("build", "0.39-preview", "--target", "hive", "-o", archive)
    assert not sealed.returncode, sealed
    source.unlink()
    shutil.rmtree(library)
    recipient = {**os.environ, "PATH": "", "BPACK_CACHE": str(tmp_path / "recipient-cache")}
    replay = subprocess.run([native.engine(), "run", archive], cwd=tmp_path, env=recipient,
                            capture_output=True, text=True, timeout=120)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


def test_preview_go_time_preserves_nanoseconds_in_an_offline_hive(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    from b_lang import native

    pytest.importorskip("PyInstaller")
    library = tmp_path / "calendar"
    library.mkdir()
    (library / "go.mod").write_text("module local/calendar\n\ngo 1.22\n", encoding="utf-8")
    (library / "calendar.go").write_text("""package calendar
import "time"

func Shift(value time.Time, nanos int64) time.Time {
    return value.Add(time.Duration(nanos))
}

func InvalidResult() time.Time {
    return time.Date(10000, 1, 1, 0, 0, 0, 0, time.UTC)
}

func SecondOffset() time.Time {
    return time.Unix(0, 0).In(time.FixedZone("historical", 45))
}
""", encoding="utf-8")
    source = tmp_path / "timestamp.bee"
    imports = 'use go:"time" as clock\nuse go:"./calendar" as calendar\n'
    program = imports + '''
let input: Text = clock.Parse("2006-01-02T15:04:05Z07:00", "2026-03-29T01:59:59.123456789+05:45")
print input
print calendar.Shift(input, 2)
'''
    expected = "2026-03-29T01:59:59.123456789+05:45\n2026-03-29T01:59:59.123456791+05:45\n"
    command = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def invoke(action, edition, *args):
        return subprocess.run([*command, action, source, "--strict", "--edition", edition, *args],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=180)

    source.write_text(program, encoding="utf-8")
    live = invoke("run", "0.39-preview")
    assert (live.returncode, live.stdout, live.stderr) == (0, expected, ""), live
    old = invoke("check", "0.38")
    assert old.returncode and "go package time has no function B can type" in old.stderr, old

    for expression, error in (
        ("calendar.Shift(17, 1)", "expected Text"),
        ('calendar.Shift("not a timestamp", 1)', "cannot parse"),
        ("calendar.InvalidResult()", "year outside of range"),
        ("calendar.SecondOffset()", "offset is not a whole minute"),
    ):
        source.write_text(imports + "print " + expression + "\n", encoding="utf-8")
        broken = invoke("run", "0.39-preview")
        assert broken.returncode and not broken.stdout and error in broken.stderr, broken

    # A local package may also have the name time. Do not bind its unrelated Time.
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "go.mod").write_text("module local/pretend\n\ngo 1.22\n", encoding="utf-8")
    (fake / "fake.go").write_text("package time\ntype Time struct{ Value int }\nfunc Value() Time { return Time{} }\n",
                                encoding="utf-8")
    source.write_text('use go:"./fake" as fake\nprint fake.Value()\n', encoding="utf-8")
    unsupported = invoke("check", "0.39-preview")
    assert unsupported.returncode and "go package ./fake has no function B can type" in unsupported.stderr, unsupported

    source.write_text(program, encoding="utf-8")
    hive = tmp_path / "clock.hive"
    built = invoke("build", "0.39-preview", "--target", "hive", "-o", str(hive))
    assert not built.returncode, built
    source.unlink()
    shutil.rmtree(library)
    recipient = {**os.environ, "PATH": "", "BPACK_CACHE": str(tmp_path / "recipient-cache")}
    replay = subprocess.run([native.engine(), "run", hive], cwd=tmp_path, env=recipient,
                            capture_output=True, text=True, timeout=120)
    assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


def test_preview_go_duration_crosses_as_exact_int_nanoseconds(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    library = tmp_path / "duration"
    library.mkdir()
    (library / "go.mod").write_text("module local/duration/v2\n\ngo 1.22\n", encoding="utf-8")
    (library / "lib.go").write_text(
        'package duration\nimport "time"\n'
        'func Format(value time.Duration) string {return value.String()}\n'
        'type Duration int64\nfunc Unsupported(value Duration) Duration {return value}\n',
        encoding="utf-8",
    )
    source = tmp_path / "durations.bee"
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    cli = [sys.executable, "-m", "b_lang.cli"]
    imports = 'use go:"time" as clock\nuse go:"./duration" as deadline\n'

    def call(action):
        return subprocess.run([*cli, action, source, "--strict", "--edition", "0.39-preview"],
                              cwd=tmp_path, env=env, capture_output=True, timeout=180)
    source.write_text(imports + '''
let value: Int = clock.ParseDuration("2562047h47m16.854775807s")
print value
print deadline.Format(value)
print deadline.Format(clock.ParseDuration("-1ns"))
''', encoding="utf-8")
    ran = call("run")
    expected = b"9223372036854775807\n2562047h47m16.854775807s\n-1ns\n"
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, expected, b""), ran
    for statement, action, message in (
        ('print deadline.Format("1ns")', "check", b"expected Int"),
        ('print deadline.Format(9223372036854775808)', "run", b"cannot unmarshal number"),
        ('print deadline.Unsupported(1)', "check", b"Unsupported"),
    ):
        source.write_text(imports + statement + "\n", encoding="utf-8")
        bad = call(action)
        assert bad.returncode and not bad.stdout and message in bad.stderr, bad


@pytest.mark.parametrize(("module", "version"), [
    ("example.test/simple", "v0.0.0"),
    ("example.test/decimal/v2", "v2.0.0"),
    ("example.test/parser/v10", "v10.0.0"),
    ("example.test/namesv2", "v0.0.0"),
    ("gopkg.in/yaml.v3", "v3.0.0"),
    ("gopkg.in/yaml.v1", "v1.0.0"),
])
def test_go_local_placeholder_version_matches_module_path(module, version):
    from b_lang.goadapter import _local_require_version
    assert _local_require_version(module) == version


@pytest.fixture
def go_query_case(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys


    library = tmp_path / "formatter"
    library.mkdir()
    (library / "go.mod").write_text("module example.test/query\n\ngo 1.22\n", encoding="utf-8")
    (library / "query.go").write_text(
        'package formatter\nimport "net/url"\n'
        'func Encode(values url.Values) string { return values.Encode() }\n'
        'type Values map[string][]string\n'
        'func Fake() Values { return Values{} }\n',
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    source = tmp_path / "query.bee"
    cli = [sys.executable, "-m", "b_lang.cli"]
    imports = 'use go:"net/url" as q\nuse go:"./formatter" as f\n'
    body = '''let fields: Dict[Text, List[Text]] = q.ParseQuery(read_input())
print f.Encode(fields)
'''
    expected = b"empty=&r%C3%A4k=%F0%9F%90%9D&tag=b+two&tag=a&tag=\n"

    def invoke(action, *opts, data=None):
        return subprocess.run([*cli, action, source, "--edition", "0.39-preview", "--strict", *opts],
                              cwd=tmp_path, env=env, input=data, capture_output=True, timeout=180)

    source.write_text(imports + body, encoding="utf-8")
    query = b"tag=b+two&empty&tag=a&r%C3%A4k=%F0%9F%90%9D&tag="
    return source, library, imports, query, expected, invoke


def test_go_query_multimap_preserves_repeated_values_order_and_bad_escape(go_query_case):
    source, _, imports, query, expected, invoke = go_query_case
    for payload, answer in ((query, expected), (b"", b"\n")):
        result = invoke("run", data=payload)
        assert (result.returncode, result.stdout, result.stderr) == (0, answer, b""), result
    for payload, diagnostic in (
        (b"tag=ok&bad=%GG", b"invalid URL escape"),
        (b"tag=ok&bad=%FF", b"contains invalid UTF-8"),
        (b"tag=ok&%FF=bad", b"contains invalid UTF-8"),
    ):
        bad = invoke("run", data=payload)
        assert bad.returncode and not bad.stdout and diagnostic in bad.stderr, bad
    source.write_text(imports + "print f.Fake()\n", encoding="utf-8")
    bad = invoke("check")
    assert bad.returncode and not bad.stdout and b"not a function B can type" in bad.stderr, bad


def test_go_query_multimap_replays_offline(go_query_case, tmp_path):
    import os
    import subprocess

    from b_lang import native

    pytest.importorskip("PyInstaller", reason="Go Hive sealing needs the bpack extra")
    source, library, _, query, expected, invoke = go_query_case
    hive = tmp_path / "query.hive"
    built = invoke("build", "--target", "hive", "-o", str(hive))
    assert built.returncode == 0, built
    engine = native.engine()
    source.unlink()
    shutil.rmtree(library)
    recipient = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "fresh")}
    if os.name == "nt":
        recipient.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    result = subprocess.run([engine, "run", hive], cwd=tmp_path, env=recipient, input=query,
                            capture_output=True, timeout=120)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
    bad = subprocess.run([engine, "run", hive], cwd=tmp_path, env=recipient, input=b"tag=%FF",
                         capture_output=True, timeout=120)
    assert bad.returncode and not bad.stdout and b"contains invalid UTF-8" in bad.stderr, bad


def test_preview_go_text_multimaps_read_mime_headers_and_run_offline(tmp_path):
    import hashlib
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys

    from b_lang import native

    pytest.importorskip("PyInstaller")
    library = tmp_path / "headers"
    library.mkdir()
    (library / "go.mod").write_text("module local/headers\n\ngo 1.22\n", encoding="utf-8")
    (library / "headers.go").write_text(
        'package headers\nimport ("bufio"; "net/textproto"; "strings")\n'
        'func Parse(text string) (textproto.MIMEHeader, error) {\n'
        '  return textproto.NewReader(bufio.NewReader(strings.NewReader(text))).ReadMIMEHeader()\n'
        '}\n'
        'func Copy(h textproto.MIMEHeader) textproto.MIMEHeader { h["Explicit-Empty"] = []string{}; return h }\n'
        'func Count(h textproto.MIMEHeader, key string) int { return len(h[key]) }\n'
        'func First(h map[string][]string, key string) string { return textproto.MIMEHeader(h).Get(key) }\n'
        'func BadList() textproto.MIMEHeader { return textproto.MIMEHeader{"Something": nil} }\n'
        'func BadMap() textproto.MIMEHeader { return nil }\n'
        'func BadText() textproto.MIMEHeader { return textproto.MIMEHeader{"Something": {"\\xff"}} }\n',
        encoding="utf-8",
    )
    direct_source, direct = tmp_path / "direct.go", tmp_path / "direct"
    direct_source.write_text(
        'package main\nimport ("bufio"; "encoding/json"; "fmt"; "net/textproto"; "os")\n'
        'func main() { h,e:=textproto.NewReader(bufio.NewReader(os.Stdin)).ReadMIMEHeader();'
        'if e!=nil { panic(e) }; h["Explicit-Empty"]=[]string{};'
        'json.NewEncoder(os.Stdout).Encode(h); fmt.Println(len(h["X-Label"])); fmt.Println(h.Get("x-label")) }\n',
        encoding="utf-8",
    )
    subprocess.run(["go", "build", "-o", direct, direct_source], check=True, timeout=60)
    source, hive = tmp_path / "mail.bee", tmp_path / "mail.hive"
    imports = 'use go:"./headers" as parser\n'
    program = imports + (
        'let h: Dict[Text, List[Text]] = parser.Parse(read_input())\n'
        'let summary = parser.Copy(h)\n'
        'print write_typed_json(summary)\n'
        'print parser.Count(summary, "X-Label")\n'
        'print parser.First(summary, "x-label")\n'
    )
    cli = [sys.executable, "-m", "b_lang.cli"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    def call(action, *flags, data=None, edition="0.39-preview"):
        return subprocess.run([*cli, action, source, "--strict", "--edition", edition, *flags],
                              cwd=tmp_path, env=env, input=data, capture_output=True, timeout=180)

    def decode(stdout):
        obj, count, value = stdout.decode().split("\n", 2)
        return json.loads(obj), int(count), value

    source.write_text(program, encoding="utf-8")
    cases = (
        "X-Label: häst\nX-label: fågel\nSubject: one\n next\n\n",
        "X-Label:\nX-Label: two\nX-Other:\n\n",
        "Subject: no label\n\n",
        "\n",
    )
    expected = []
    for case in cases:
        raw = case.encode("utf-8")
        answer = decode(subprocess.check_output([direct], input=raw, timeout=10))
        live = call("run", data=raw)
        assert not live.returncode and not live.stderr and decode(live.stdout) == answer, live
        expected.append((raw, answer))
    assert expected[0][1] == ({"Explicit-Empty": [], "X-Label": ["häst", "fågel"],
                               "Subject": ["one next"]}, 2, "häst\n")
    assert expected[1][1][0]["X-Label"] == ["", "two"]
    assert "X-Label" not in expected[2][1][0]
    old = call("check", edition="0.38")
    assert old.returncode, old
    for expr, diagnostic in (
        ("parser.Copy(42)", b"E_TYPE"),
        ("parser.BadList()", b"value list cannot be nil"),
        ("parser.BadMap()", b"MIMEHeader cannot be nil"),
        ("parser.BadText()", b"contains invalid UTF-8"),
    ):
        source.write_text(imports + "print " + expr + "\n", encoding="utf-8")
        failed = call("run")
        assert failed.returncode and not failed.stdout and diagnostic in failed.stderr, failed
    source.write_text(program, encoding="utf-8")
    built = call("build", "--target", "hive", "-o", hive)
    assert not built.returncode, built
    source.unlink()
    direct_source.unlink()
    shutil.rmtree(library)
    recipient = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "recipient-cache")}
    for raw, answer in expected:
        replay = subprocess.run([native.engine(), "run", hive], input=raw, env=recipient, cwd=tmp_path,
                                capture_output=True, timeout=120)
        assert not replay.returncode and not replay.stderr and decode(replay.stdout) == answer, replay
    print("4 MIME cases matched direct Go and offline Hive; 4 unsupported values rejected")
    print("Hive", hive.stat().st_size, hashlib.sha256(hive.read_bytes()).hexdigest())
