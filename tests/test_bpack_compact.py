"""Both writers preserve the same compact wire contract; malformed capsules never start."""
import hashlib
import json
from pathlib import Path
import subprocess
import zlib

import pytest

from b_lang import bpack, native


@pytest.mark.parametrize("writer", ["b", "bvm"])
def test_compact_program_is_portable_and_independently_decodable(tmp_path, writer):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("print 6*7\n")
    output = src.with_suffix(".bpack")
    if writer == "b":
        bpack.build(src, output, edition="0.33")
    else:
        subprocess.run([vm, "build", src, "--target", "bpack", "--edition", "0.33", "-o", output], check=True)
    src.unlink()
    data = output.read_bytes()
    assert data[:4] == b"BPB1"
    assert data[4:36] == hashlib.sha256(data[36:]).digest()
    inflater = zlib.decompressobj(wbits=-15)
    raw = inflater.decompress(data[36:]) + inflater.flush()
    assert inflater.eof and not inflater.unused_data
    manifest = json.loads(subprocess.check_output([vm, "inspect", output]))
    assert manifest["edition"] == json.loads(raw)["language_edition"] == "0.33"
    f, = manifest["targets"][0]["files"]
    assert f["sha256"] == hashlib.sha256(raw).hexdigest() and f["size"] == len(raw)
    assert subprocess.check_output([vm, "verify", output]).startswith(b"Verified 1 ")
    assert subprocess.check_output([vm, "run", output], text=True) == "42\n"
    assert subprocess.check_output([vm, output], text=True) == "42\n"

    def repack(stream):
        return b"BPB1" + hashlib.sha256(stream).digest() + stream

    unmarked = json.loads(raw)
    del unmarked["language_edition"]
    mutated = bytearray(data)
    mutated[4] ^= 1
    for invalid in [mutated, data[:-1], data + b"x", repack(data[36:] + b"x"),
                    repack(zlib.compress(json.dumps(unmarked).encode(), wbits=-15))]:
        output.write_bytes(invalid)
        for action in ["run", "verify", "inspect"]:
            result = subprocess.run([vm, action, output], capture_output=True)
            assert result.returncode and not result.stdout


def test_requirements_and_unmarked_bir_keep_the_zip_representation(tmp_path):
    vm = native.engine()
    src = tmp_path / "answer.bee"
    src.write_text("print 42\n")
    package = src.with_suffix(".bpack")
    bpack.build(src, package, external_requirements=["archive keeper"])
    assert package.read_bytes().startswith(b"PK")
    assert json.loads(subprocess.check_output([vm, "inspect", package]))["external_requirements"] == ["archive keeper"]
    legacy = Path(__file__).parent / "native_fixtures/v1.bir"
    subprocess.run([vm, "build", legacy, "--target", "bpack", "--edition", "0.1", "-o", package], check=True)
    assert package.read_bytes().startswith(b"PK")
    manifest = json.loads(subprocess.check_output([vm, "inspect", package]))
    assert manifest["edition"] == "0.1"
    assert subprocess.check_output([vm, package], text=True) == "42\n"


def test_oversized_compact_extent_rejected_before_decompression(tmp_path):
    vm = native.engine()
    path = tmp_path / "too-big.bpack"
    with path.open("wb") as stream:
        stream.write(b"BPB1")
        stream.truncate((256 << 20) + 37)
    result = subprocess.run([vm, "verify", path], capture_output=True)
    assert result.returncode and b"oversized" in result.stderr
