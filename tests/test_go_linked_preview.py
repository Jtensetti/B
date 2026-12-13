"""Go-linked Preview Hives must run the same calls without Python or worker binaries."""

import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from test_go_multi_result_preview import cli, rejected, success

from b_lang import native
from scripts.release_interop import replay

pytestmark = pytest.mark.skipif(
    sys.platform not in ("linux", "darwin") or not shutil.which("go"),
    reason="linked Go Hive requires Linux or macOS and Go",
)


PROGRAM = """use go:"bytes" as octets
use go:"strings" as str
use go:"sort" as order
use go:"net/url" as url
use go:"unicode/utf8" as utf
use go:"math/bits" as bits
foreign url.QueryUnescape(Text) -> Option[Text] on error
let parts = str.Cut(read_input(), "|")
let head = utf.DecodeRuneInString(parts.v0)
let decoded = url.QueryUnescape(parts.v1)
let base = if parts.v0 == "badurl" then "https://%zz" else "https://example.org/v1"
let joined = url.JoinPath(base, ["old", "..", "book"])
let missing = octets.nullable.Cut([65, 66], [58])
let empty = octets.nullable.Cut([65, 58], [58])
let item = if parts.v0 == "overflow" then 256 else 255
let packet = octets.outputs.Cut([0, 58, item], [58])
let values = [8, -2, 8, 0]
let ranked = order.outputs.Ints(values)
let divisor = if parts.v0 == "panic" then 0 else 4
let division = bits.Div32(0, 29, divisor)
print write_typed_json(parts)
print write_typed_json(head)
print write_typed_json(decoded)
print write_typed_json(joined)
print write_typed_json(missing)
print write_typed_json(empty)
print write_typed_json(packet)
print write_typed_json(ranked)
print write_typed_json(values)
print write_typed_json(division)
"""

PACKAGES = {"bytes", "strings", "sort", "net/url", "unicode/utf8", "math/bits"}


def check_payload(path):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        assert manifest["edition"] == "0.39-preview"
        (target,) = manifest["targets"]
        assert target["entry"] == "bee-go-runner"
        assert target["args"] == ["@file:program.bir", "@file:hosts/hosts.json"]
        files = {f["path"]: f for f in target["files"]}
        assert len(target["files"]) == 3
        assert set(files) == {"bee-go-runner", "program.bir", "hosts/hosts.json"}
        assert {k for k, item in files.items() if item["executable"]} == {"bee-go-runner"}
        expected = ["bpack.json", *("blobs/" + item["sha256"] for item in files.values())]
        assert sorted(archive.namelist()) == sorted(expected)
        routes = json.loads(archive.read("blobs/" + files["hosts/hosts.json"]["sha256"]))
        assert routes == {"go:" + name: "go-linked" for name in PACKAGES}


def exercise(invoke):
    results = []
    for label, query, rune, width, decoded in (
        ("🐝blomma", "a+b%2F%C3%A5", 128029, 4, "a b/å"),
        ("Åre", "%GG", 197, 2, None),
        ("Malmö", "%FF", 77, 1, None),
    ):
        result = invoke(f"{label}|{query}".encode())
        actual = [json.loads(line) for line in success(result)]
        expected = [
            {"v0": label, "v1": query, "v2": True},
            {"v0": rune, "v1": width},
            decoded,
            "https://example.org/v1/book",
            {"v0": [65, 66], "v1": None, "v2": False},
            {"v0": [65], "v1": [], "v2": True},
            {"a0": [0, 58, 255], "a1": [58], "v0": [0], "v1": [255], "v2": True},
            {"a0": [-2, 0, 8, 8]},
            [8, -2, 8, 0],
            {"v0": 7, "v1": 1},
        ]
        # Distinguish booleans, integers and floats even where Python compares them equal.
        assert json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True)
        results.append(result.stdout)
    for data, method, detail in (
        (b"badurl|a", b"net/url.JoinPath", b"invalid URL escape"),
        (b"overflow|a", b"bytes.outputs.Cut", b"uint8"),
        (b"panic|a", b"math/bits.Div32", b"panic: runtime error: integer divide by zero"),
    ):
        result = invoke(data)
        # A recovered provider panic is itself a Go call error, never a VM crash.
        assert result.returncode == 1 and not result.stdout, result
        assert result.stderr.startswith(b"B run: Go " + method + b": ") and detail in result.stderr, result
        assert len(result.stderr.splitlines()) == 1
        results.append(result.stderr)
    return results


def test_linked_stdlib_after_relocation(tmp_path):
    project = tmp_path / "source"
    project.mkdir()
    app = project / "example.bee"
    app.write_text(PROGRAM, encoding="utf-8")
    live = exercise(lambda data: cli(app, "run", data=data))
    built = project / "program.hive"
    success(cli(app, "build", "--go-linked", "--target", "hive", "-o", built))
    check_payload(built)
    digest = hashlib.sha256(built.read_bytes()).hexdigest()
    recipient = tmp_path / "new home"
    recipient.mkdir()
    hive = built.rename(recipient / "relocated.hive")
    shutil.rmtree(project)
    engine = Path(native.engine()).resolve()
    sealed = exercise(lambda data: replay(engine, hive, digest, data, managed=True))
    assert sealed == live
    rejected(replay(engine, hive, "0" * 64, b"wrong|digest", managed=True), b"SHA-256 mismatch")
    assert hashlib.sha256(hive.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize(
    "program",
    [
        'use go:"./local" as lib\nprint lib.Double(8)',
        'use go:"os" as env\nprint env.LookupEnv("BEE_LINKED_TEST")',
        'use go:"math" as maths\nprint maths.Frexp(24.0).v0',
        'use go:strings as str\nprint str.ToUpper("a")',
        'use go:"strings" as str\nprint str.ToUpper("a")',
    ],
)
def test_go_linked_rejects_unsupported_calls_without_fallback(tmp_path, program):
    if '"./local"' in program:
        package = tmp_path / "local"
        package.mkdir()
        (package / "go.mod").write_text("module local/double\n\ngo 1.22\n", encoding="utf-8")
        (package / "double.go").write_text(
            "package double\nfunc Double(x int) int { return 2*x }\n", encoding="utf-8"
        )
    source = tmp_path / "client.bee"
    source.write_text(program + "\n", encoding="utf-8")
    success(cli(source, "check"))
    output = tmp_path / "previous.hive"
    output.write_bytes(b"prior release")
    failed = cli(source, "build", "--target", "hive", "--go-linked", "-o", output)
    assert failed.returncode == 1 and not failed.stdout, failed
    assert b"E_GO_LINKED" in failed.stderr or b"E_GO_NATIVE" in failed.stderr, failed
    assert b"Traceback" not in failed.stderr and b"panic:" not in failed.stderr
    assert output.read_bytes() == b"prior release"
