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
