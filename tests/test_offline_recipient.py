"""Hive refuses a cache that is writable by other users."""
import subprocess

from scripts import offline_recipient


def test_empty_docker_recipient_uses_private_executable_cache(tmp_path, monkeypatch):
    engine = tmp_path / "engine"
    hive = tmp_path / "old.hive"
    engine.write_bytes(b"runner")
    hive.write_bytes(b"sealed")
    monkeypatch.setenv("BEE_EMPTY_IMAGE", "empty")
    monkeypatch.setattr(offline_recipient, "_stage_abi", lambda root, managed: None)
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: args)
    command = offline_recipient.run(engine, hive, "--expect-sha256", "0" * 64)
    assert "--network=none" in command and "--read-only" in command
    assert "BPACK_CACHE=/cache" in command
    assert command[command.index("--tmpfs") + 1] == "/cache:exec,mode=0700"
    assert not any("receipt.json" in part for part in command)
    command = offline_recipient.run(engine, hive, "--publication", "0" * 64 + "=/receipt.json",
                                    publication=b"approved")
    assert any(part.endswith(":/receipt.json:ro") for part in command)
