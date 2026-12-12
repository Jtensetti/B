"""Binary input preserves all byte values, without interpreting them as text."""
import json
import os
import shutil
import subprocess
import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_binary_input_is_exact_in_both_frontends_and_hive(tmp_path, frontends):
    source = tmp_path / "binary.bee"
    source.write_text(
        "let data: List[Int] = read_bytes()\n"
        "print write_typed_json(data)\n"
        "print write_typed_json(read_bytes())\n",
    )
    cases = (b"", b"\x00\xff\xfe\r\n\x80", bytes(range(256)) * 2)
    archives = []
    for i, cmd in enumerate(frontends):
        frozen = invoke(cmd, source, "check", "0.38")
        assert frozen.returncode and "read_bytes" in frozen.stderr, frozen
        for data in cases:
            direct = subprocess.run([*cmd, "run", source, "--edition", PREVIEW], input=data,
                                    capture_output=True, timeout=30)
            assert direct.returncode == 0 and not direct.stderr, direct
            assert list(map(json.loads, direct.stdout.splitlines())) == [list(data), []]
        archive = tmp_path / f"binary-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        for data in cases:
            replay = subprocess.run([*frontends[1], "run", archive], input=data, capture_output=True,
                                    timeout=30, cwd=tmp_path, env=env)
            assert replay.returncode == 0 and not replay.stderr, replay
            assert list(map(json.loads, replay.stdout.splitlines())) == [list(data), []]


def test_preview_binary_input_has_arity_and_console_effect_and_can_be_shadowed(tmp_path, frontends):
    source = tmp_path / "binary.bee"
    for cmd in frontends:
        source.write_text("print read_bytes(1)\n")
        invalid = invoke(cmd, source, "check", PREVIEW)
        assert invalid.returncode and "E_ARITY" in invalid.stderr, invalid
        source.write_text("fn bytes() -> List[Int] pure = read_bytes()\nprint bytes()\n")
        effect = invoke(cmd, source, "check", PREVIEW)
        assert effect.returncode and "E_EFFECT" in effect.stderr, effect
        source.write_text("fn read_bytes() -> Int = 17\nprint read_bytes()\n")
        for edition in ("0.38", PREVIEW):
            shadowed = invoke(cmd, source, "run", edition)
            assert (shadowed.returncode, shadowed.stdout, shadowed.stderr) == (0, "17\n", ""), shadowed


def test_preview_binary_input_is_exact_in_node_lowering(tmp_path, frontends):
    if not shutil.which("node"):
        pytest.skip("Node is not installed")
    source = tmp_path / "binary.bee"
    source.write_text("print write_typed_json(read_bytes())\n")
    data = b"\x00\xfe\xff\r\n\x80"
    direct = subprocess.run([*frontends[0], "run", source, "--edition", PREVIEW, "--backend", "js"],
                            input=data, capture_output=True, timeout=30)
    assert direct.returncode == 0 and not direct.stderr, direct
    assert json.loads(direct.stdout) == list(data)


def test_preview_binary_payload_survives_text_headers_and_python_export(tmp_path, frontends):
    import sys

    source = tmp_path / "header.bee"
    source.write_text(
        "print next_line()\n"
        "print next_line()\n"
        "print write_typed_json(read_bytes())\n"
        "print write_typed_json(read_bytes())\n",
        encoding="utf-8",
    )
    generated = tmp_path / "header.py"
    built = invoke(frontends[0], source, "build", PREVIEW, "--target", "py", "-o", generated)
    assert built.returncode == 0, built
    payload = b"\x00\xff\xfe\r\n\x80" + bytes(range(256))
    data = b"content-type: bytes\r\nheader two\n" + payload

    def check(cmd, env=None):
        answer = subprocess.run(cmd, input=data, cwd=tmp_path, env=env, capture_output=True, timeout=30)
        assert answer.returncode == 0 and not answer.stderr, answer
        lines = answer.stdout.splitlines()
        assert lines[:2] == [b"content-type: bytes", b"header two"]
        assert list(map(json.loads, lines[2:])) == [list(payload), []]

    archives = []
    for i, cmd in enumerate(frontends):
        check([*cmd, "run", source, "--edition", PREVIEW])
        archive = tmp_path / f"header-{i}.hive"
        sealed = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        archives.append(archive)
    source.unlink()
    check([sys.executable, generated])
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        check([*frontends[1], "run", archive], clean)


def test_binary_summary_counts_invalid_text_and_keeps_stdin_position(tmp_path, frontends):
    source = tmp_path / "inspect.bee"
    source.write_text('''print next_line()
let s = summarize byte in read_bytes() {
  total: count
  zeros: count where byte == 0
  separators: count where byte == 10 or byte == 13
  high: count where byte >= 128
  nonzero_sum: sum byte where not (byte == 0)
}
print write_typed_json(s)
print tally(read_bytes())
''', encoding="utf-8")
    inputs = (b"", b"\x00\xff\xfe\r\n\x80", bytes(range(256)) * 300)
    def verify(cmd, env=None):
        for data in inputs:
            reply = subprocess.run(cmd, input=b"header\r\n" + data,
                                   capture_output=True, timeout=30, env=env)
            assert not reply.returncode and not reply.stderr, reply
            header, report, tail = reply.stdout.splitlines()
            assert header == b"header" and tail == b"0"
            assert json.loads(report) == {
                "total": len(data), "zeros": data.count(0),
                "separators": data.count(10) + data.count(13),
                "high": sum(b >= 128 for b in data), "nonzero_sum": sum(data),
            }

    hives = []
    for i, cmd in enumerate(frontends):
        verify([*cmd, "run", source, "--edition", PREVIEW])
        archive = tmp_path / f"report-{i}.hive"
        result = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert not result.returncode, result
        hives.append(archive)
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        receiver.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for hive in hives:
        verify([*frontends[1], "run", hive], receiver)


def test_preview_python_read_input_uses_utf8_not_console_encoding(monkeypatch):
    import io
    import sys

    from b_lang._preview_stdin import b_preview_stdin_text

    text = "\U00011f54.\U00011f55\r\nMalmö\rLund"
    console = io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="cp1252")
    monkeypatch.setattr(sys, "stdin", console)
    assert b_preview_stdin_text() == "\U00011f54.\U00011f55\nMalmö\nLund"
    assert b_preview_stdin_text() == ""
    bad = io.TextIOWrapper(io.BytesIO(b"\xff"), encoding="latin-1")
    monkeypatch.setattr(sys, "stdin", bad)
    with pytest.raises(UnicodeDecodeError):
        b_preview_stdin_text()


def test_preview_generated_js_text_input_matches_reference_decoding(tmp_path, frontends):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    source = tmp_path / "read.bee"
    source.write_text('print write_typed_json(read_input())\n', encoding="utf-8")
    preview = tmp_path / "preview.cjs"
    frozen = tmp_path / "frozen.cjs"
    for path, edition in ((preview, PREVIEW), (frozen, "0.38")):
        result = invoke(frontends[0], source, "build", edition, "--target", "js", "-o", path)
        assert result.returncode == 0, result
    samples = (
        (b"", ""),
        (b"A\r\nB\rC\n", "A\nB\nC\n"),
        ("\ufeffräk🐝\r\r\n".encode(), "\ufeffräk🐝\n\n"),
        (b"A\xffB", None),
        (b"\xf0\x9f\x90", None),
    )
    for data, want in samples:
        reference = subprocess.run([*frontends[0], "run", source, "--edition", PREVIEW], input=data,
                                   capture_output=True, timeout=30)
        generated = subprocess.run([node, preview], input=data, capture_output=True, timeout=30)
        if want is None:
            assert reference.returncode and not reference.stdout, reference
            assert generated.returncode and not generated.stdout, generated
        else:
            assert (generated.returncode, generated.stdout, generated.stderr) == (
                0, reference.stdout, b""), generated
            assert reference.returncode == 0 and json.loads(reference.stdout) == want, reference
    for data, want in ((b"A\r\nB\r", "A\r\nB\r"), (b"A\xffB", "A\ufffdB")):
        generated = subprocess.run([node, frozen], input=data, capture_output=True, timeout=30)
        assert generated.returncode == 0 and json.loads(generated.stdout) == want, generated


def test_preview_native_text_input_uses_strict_utf8_without_changing_old_bir(tmp_path, frontends):
    simple = tmp_path / "input.bee"
    simple.write_text('print write_typed_json(read_input())\n', encoding="utf-8")
    summary = tmp_path / "summary.bee"
    summary.write_text(
        'let report = summarize line in cut_text(read_input(), "\\n") {\n'
        '    errors: count where begins_with(line, "ERROR ")\n'
        '    records: count\n'
        '}\nprint write_typed_json(report)\n', encoding="utf-8")
    old = tmp_path / "previous.hive"
    built = invoke(frontends[1], simple, "build", "0.38", "--target", "hive", "-o", old)
    assert built.returncode == 0, built
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    archived = subprocess.run([*frontends[1], "run", old], input=b"A\r\nB\r", env=clean, capture_output=True, timeout=30)
    assert archived.returncode == 0 and json.loads(archived.stdout) == "A\r\nB\r", archived
    for source in (simple, summary):
        paths = [[*frontend, "run", source, "--edition", PREVIEW] for frontend in frontends]
        for i, frontend in enumerate(frontends):
            hive = tmp_path / f"{source.stem}-{i}.hive"
            made = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", hive)
            assert made.returncode == 0, made
            paths.append([*frontends[1], "run", hive])
        samples = [
            (b"ERROR A\r\nOK B\rERROR C", "ERROR A\nOK B\nERROR C", {"errors": 2, "records": 3}),
            ("\ufeffräk🐝\r\n".encode(), "\ufeffräk🐝\n", {"errors": 0, "records": 2}),
            (b"A" * 32767 + "🐝\r\nERROR C".encode(), "A" * 32767 + "🐝\nERROR C", {"errors": 1, "records": 2}),
            (b"ERROR A\r\xff", None, None),
            (b"ERROR A\n\xf0\x9f\x90", None, None),
        ]
        for command in paths:
            for data, text, counts in samples:
                want = text if source == simple else counts
                got = subprocess.run(command, input=data, env=clean if str(command[-1]).endswith(".hive") else None,
                                     capture_output=True, timeout=30)
                if want is None:
                    assert got.returncode and not got.stdout and b"utf-8" in got.stderr.lower(), got
                    if command[0] == frontends[1][0]:
                        assert got.stderr == b"E_VALUE: invalid UTF-8 in read_input\n", got
                else:
                    assert got.returncode == 0 and not got.stderr and json.loads(got.stdout) == want, got
