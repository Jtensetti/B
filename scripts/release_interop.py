"""Replay a sealed delivery in a fresh directory, or require OS isolation for release evidence."""
import os
from pathlib import Path
import subprocess
import tempfile


def replay(bvm: Path, hive: Path, sha256: str, data: bytes, *,
           managed: bool = False) -> subprocess.CompletedProcess[bytes]:
    flags = ("--expect-sha256", sha256)
    if os.getenv("BEE_CLEAN_RECIPIENT") == "1":
        from scripts.offline_recipient import run

        return run(bvm, hive, *flags, stdin=data, managed=managed)
    # This exercises relocation only. Do not count it as an offline release check.
    with tempfile.TemporaryDirectory(prefix="bee-replay-") as home:
        env = {"PATH": "", "HOME": home, "BPACK_CACHE": str(Path(home) / "cache")}
        if os.name == "nt":
            env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=home, TMP=home, TEMP=home)
        return subprocess.run(
            [bvm.resolve(), "run", *flags, hive.resolve()], cwd=home, input=data,
            env=env,
            capture_output=True, timeout=120,
        )
